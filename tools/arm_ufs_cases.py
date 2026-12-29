"""Deterministic, detached UFS planner vectors. No images, devices, file inputs or system calls."""
from __future__ import annotations

import ctypes as ct
from dataclasses import dataclass, replace
import struct

BLOCK = 4096
MASK = (1 << 32)-1
MAX = (1 << 64)-1
OPEN, NEXT, COMPLETE = "jh_ufs_open", "jh_ufs_next", "jh_ufs_complete"
PLAN = struct.Struct("<6Q5I4x")
REQUEST = struct.Struct("<5Q2I")
EVIDENCE = struct.Struct("<10Q6I32s")
SPAN = struct.Struct("<QQ")
REPLY = struct.Struct("<2Q4I32s")
CHUNK_BYTES = 80
TOKEN = 0x89ABCDEF76543210
SESSION = 0x1ABCDEF12
# Small synthetic offsets, never dereferenced. No pointer or address is passed as a register.
BASE = 11*BLOCK


@dataclass(frozen=True)
class Cursor:
    token: int = TOKEN
    ordinal: int = 0
    base: int = 21
    total: int = 37
    completed: int = 0
    scratch: int = BASE
    state: int = 1
    lun: int = 1
    limit: int = 16
    pending: int = 0
    tag: int = 0

    def packed(self):
        return PLAN.pack(self.token, self.ordinal, self.base, self.total, self.completed,
                         self.scratch, self.state, self.lun, self.limit, self.pending, self.tag)

    def flight(self):
        return replace(self, state=2, ordinal=self.ordinal+1, tag=self.ordinal % 255+1,
                       pending=min(self.limit, self.total-self.completed))

    def success(self):
        done = self.completed+self.pending
        return replace(self, completed=done, pending=0, state=3 if done == self.total else 1)


@dataclass(frozen=True)
class Case:
    label: str
    name: str
    args: tuple
    status: int
    expected_plan: bytes | None


def request(session=SESSION, token=TOKEN, pos=1, count=37, size=None, direction=1, lun=1):
    return REQUEST.pack(session, token, pos, count, count*BLOCK if size is None else size, direction, lun)


def evidence(*, first=20, end=420, scratch=BASE, pages=16, mode=1, bits=32, bank=0xB0,
             last=511, block=BLOCK, flags=255, lun=1, sliced_lun=None, sessions=None,
             left=0, right=0, trim=0):
    stop = scratch+pages*BLOCK
    capacity = struct.pack(">QI20x", last, block)
    return EVIDENCE.pack(*(sessions or (SESSION,)*4), first, end,
                         max(0, scratch-BLOCK)+left, min(MAX, stop+BLOCK)-right, scratch, stop-trim,
                         flags, lun, lun if sliced_lun is None else sliced_lun, bank, bits, mode, capacity)


def reply(p, **changes):
    values = dict(token=p.token, ordinal=p.ordinal, received=p.pending*BLOCK, ocs=0,
                  guards=1, finished=1, response=bytes((0x21, 0, p.lun & 255, p.tag & 255))+bytes(28))
    values.update(changes)
    return REPLY.pack(*values.values())


def output():
    # Sentinel in every semantic byte; keep the four ABI padding bytes deterministic.
    return bytearray(b"\xA5"*(CHUNK_BYTES-4)+bytes(4))


def open_case(label, status, req=None, ev=None, cuts=0, count=0, plan=None, want=None):
    before = bytes(PLAN.size) if plan is None else plan
    args = (bytearray(before) if before else 0, request() if req is None else req,
            evidence() if ev is None else ev, cuts, count)
    return Case(label, OPEN, args, status, want.packed() if want else before or None)


def next_case(label, plan, status=0, *, missing_output=False):
    args = (bytearray(plan.packed()) if plan else 0, 0 if missing_output else output())
    if not plan:
        return Case(label, NEXT, args, status, None)
    want = plan.flight() if status == 0 else replace(plan, state=4) if status == -7 else plan
    return Case(label, NEXT, args, status, want.packed())


def complete_case(label, plan, status=0, data=None):
    if plan is None:
        return Case(label, COMPLETE, (0, 0), status, None)
    want = plan.success() if status == 0 else replace(plan, state=4) if status == -7 else plan
    return Case(label, COMPLETE, (bytearray(plan.packed()), reply(plan) if data is None else data),
                status, want.packed())


def sequences():
    # Each step has a fresh independent input block. The previous result must reproduce it.
    for i, (lun, limit, total, scratch) in enumerate((
            (0, 1, 1, BLOCK), (1, 16, 37, BASE), (2, 3, 10, (1 << 32)+7*BLOCK),
            (3, 16, 17, (1 << 32)-17*BLOCK), (1, 7, 14, 29*BLOCK),
            (2, 5, 16, (1 << 40)+13*BLOCK))):
        name = f"series-{i}"
        high = scratch >= 1 << 32
        ev = evidence(lun=lun, scratch=scratch, pages=limit, bits=64 if high else 32,
                      bank=0xB1 if high else 0xB0)
        p = Cursor(lun=lun, limit=limit, total=total, scratch=scratch)
        yield open_case(name+"-open", 0, request(count=total, lun=lun), ev, want=p)
        while p.completed < p.total:
            suffix = "-"+str(p.ordinal)
            yield next_case(name+"-next"+suffix, p)
            p = p.flight()
            if p.ordinal == 1:
                yield next_case(name+"-already-pending", p, -6)
            yield complete_case(name+"-complete"+suffix, p)
            p = p.success()
        yield next_case(name+"-done", p, 1)
        yield complete_case(name+"-already-done", p, -6, 0)
    # Jump directly to the edge of synthetic progress, without copying any media bytes.
    for i, (base, completed, total) in enumerate(((9, 254, 257), (2, MASK-3, MASK-2))):
        p = Cursor(base=base, ordinal=completed, completed=completed, total=total, limit=1)
        while p.completed < p.total:
            key = f"progress-{i}-{p.ordinal}"
            yield next_case(key+"-next", p)
            p = p.flight()
            yield complete_case(key+"-complete", p)
            p = p.success()


def openings():
    yield open_case("open-null-request", -8, req=0)
    yield open_case("open-null-plan", -8, plan=b"")
    yield open_case("open-null-evidence", -8, ev=0)
    yield open_case("open-busy", -6, plan=Cursor().packed())
    for d in (0, 2, 255, MASK):
        yield open_case(f"direction-{d}", -1, request(direction=d), 0)
    for bit in range(8):
        yield open_case(f"evidence-flag-{bit}", -2, ev=evidence(flags=255 ^ (1 << bit)))
    for i in range(4):
        stamps = [SESSION]*4
        stamps[i] ^= (1 << 32)
        yield open_case(f"session-{i}", -2, ev=evidence(sessions=stamps))
    for i, options in enumerate(({"lun": 0}, {"sliced_lun": 3}, {"mode": 2}, {"flags": 511})):
        yield open_case(f"unknown-{i}", -2, ev=evidence(**options))
    yield open_case("zero-token", -2, req=request(token=0))
    yield open_case("zero-session", -2, req=request(session=0))
    yield open_case("reserved-lun", -2, req=request(lun=4), ev=evidence(lun=4))
    for i, options in enumerate(({"last": 7}, {"last": 1 << 32}, {"last": MAX},
                                 {"block": 512}, {"block": 4097}, {"block": 0})):
        yield open_case(f"capacity-{i}", -3, ev=evidence(**options))
    for i, options in enumerate(({"first": 0}, {"first": 421}, {"end": 20}, {"end": 512})):
        yield open_case(f"slice-{i}", -4, ev=evidence(**options))
    for i, options in enumerate(({"pos": 400}, {"pos": MAX}, {"pos": 399, "count": 2},
                                 {"count": 0}, {"count": MAX, "size": MAX},
                                 {"size": 37*BLOCK-1}, {"size": 37*BLOCK+1})):
        yield open_case(f"request-{i}", -4, req=request(**options))
    for i, options in enumerate(({"scratch": 0}, {"scratch": BASE+1}, {"trim": 1},
                                 {"scratch": 1 << 32}, {"scratch": (1 << 32)-16*BLOCK},
                                 {"scratch": (1 << 64)-17*BLOCK, "bits": 64}, {"pages": 0},
                                 {"pages": 17}, {"bank": 2}, {"bits": 40}, {"left": 1}, {"right": 1})):
        yield open_case(f"aperture-{i}", -5, ev=evidence(**options))
    lo, hi = BASE-BLOCK, BASE+17*BLOCK
    for i, (a, b) in enumerate(((lo, lo+1), (BASE+7, BASE+8), (hi-1, hi), (11, 11), (3, 1))):
        yield open_case(f"cut-{i}", -5, cuts=SPAN.pack(a, b), count=1)
    yield open_case("cut-null", -5, count=1)
    yield open_case("cut-adjacent", 0, cuts=SPAN.pack(0, lo)+SPAN.pack(hi, MAX), count=2, want=Cursor())
    cuts = b"".join(SPAN.pack(2*i, 2*i+1) for i in range(65))
    yield open_case("cut-limit", 0, cuts=cuts[:-16], count=64, want=Cursor())
    yield open_case("cut-over-limit", -5, cuts=cuts, count=65)
    yield open_case("capacity-last-32", 0, request(pos=0, count=17),
                    evidence(first=MASK-17, end=MASK, last=MASK), want=Cursor(base=MASK-17, total=17))
    yield open_case("final-valid-block", 0, request(pos=399, count=1), want=Cursor(base=419, total=1))


def states():
    yield next_case("next-null-plan", None, -8)
    yield next_case("next-null-output", Cursor(), -8, missing_output=True)
    yield complete_case("complete-null", None, -8)
    for state, code in ((0, -6), (4, -7), (9, -6)):
        yield next_case(f"next-state-{state}", Cursor(state=state), code)
    for state, code in ((0, -6), (1, -6), (4, -7)):
        yield complete_case(f"complete-state-{state}", Cursor(state=state), code, 0)
    for i, changes in enumerate(({"token": 0}, {"limit": 0}, {"limit": 17}, {"lun": 256},
                                 {"completed": 37}, {"base": 1 << 32}, {"total": MASK},
                                 {"ordinal": 1}, {"total": 0})):
        yield next_case(f"bad-ready-{i}", replace(Cursor(), **changes), -7)
    active = Cursor().flight().success().flight()
    yield complete_case("missing-reply", active, -7, 0)
    for i, fields in enumerate(({"token": TOKEN ^ (1 << 32)}, {"ordinal": 1}, {"received": 65535},
                                {"received": 0}, {"ocs": 1}, {"guards": 0}, {"guards": 2},
                                {"finished": 0}, {"finished": 2})):
        yield complete_case(f"reply-{i}", active, -7, reply(active, **fields))
    for i in range(32):
        data = bytearray(reply(active))
        data[32+i] ^= 1 << (i % 8)
        yield complete_case(f"noncanonical-byte-{i}", active, -7, bytes(data))
    for i, fields in enumerate(({"limit": 0}, {"limit": 17}, {"token": 0}, {"lun": 257},
                                {"tag": 258}, {"tag": 0}, {"ordinal": 7}, {"pending": 0},
                                {"pending": 17}, {"pending": 15}, {"base": MASK}, {"total": MASK},
                                {"completed": 37}, {"completed": 17}, {"completed": 32, "ordinal": 3, "tag": 3})):
        yield complete_case(f"bad-inflight-{i}", replace(active, **fields), -7)


def vectors():
    yield from sequences()
    yield from openings()
    yield from states()


def functions(lib):
    ptr = ct.POINTER(ct.c_uint8)
    table = {name: getattr(lib, name) for name in (OPEN, NEXT, COMPLETE)}
    for name, fn in table.items():
        fn.argtypes = [ptr, ptr, ptr, ptr, ct.c_uint32] if name == OPEN else [ptr, ptr]
        fn.restype = ct.c_int32
    return table


def host(fn, args):
    """ctypes owns independent bounded x64 copies. These never reach the supplied call()."""
    buf = []
    for index, data in enumerate(args):
        if type(data) is int:
            if index != 4 and data != 0:
                raise ValueError("non-null register in pointer argument")
            buf.append(data if index == 4 else None)
        else:
            buf.append((ct.c_uint8*len(data)).from_buffer_copy(data))
    result = fn(*buf)
    for i, data in enumerate(args):
        if type(data) is bytes and bytes(buf[i]) != data:
            raise ValueError("host changed immutable input")
    return result, [bytes(buf[i]) for i, data in enumerate(args) if type(data) is bytearray]


def run(call, lib):
    """Compare every status and every writable byte of fresh, independent local argument blocks."""
    funcs = functions(lib)
    summary = dict(cases=0, open=0, next=0, complete=0, ok=0, finished=0, denied=0,
                   quarantined=0, output_blocks=0, output_bytes=0, differences=0)
    for vector in vectors():
        status, expected = host(funcs[vector.name], vector.args)
        if status != vector.status or (vector.expected_plan is not None and expected[0] != vector.expected_plan):
            raise ValueError("x64 baseline mismatch "+vector.label)
        if vector.name == NEXT and status and type(vector.args[1]) is bytearray and expected[-1] != vector.args[1]:
            raise ValueError("x64 rejected output changed "+vector.label)
        actual = call(vector.name, *vector.args)
        if type(actual) is not int or actual != (status & MASK):
            raise ValueError("return mismatch "+vector.label)
        outputs = [bytes(arg) for arg in vector.args if type(arg) is bytearray]
        if outputs != expected:
            raise ValueError("output mismatch "+vector.label)
        summary[vector.name.removeprefix("jh_ufs_")] += 1
        summary["cases"] += 1
        summary["output_blocks"] += len(outputs)
        summary["output_bytes"] += sum(map(len, outputs))
        summary["ok" if status == 0 else "finished" if status == 1 else
                "quarantined" if status == -7 else "denied"] += 1
    return summary
