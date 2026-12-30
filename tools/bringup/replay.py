"""Independent, byte-for-byte replay against an isolated C library. Synthetic inputs only."""
from __future__ import annotations

import ctypes as c
import hashlib
import json
import random
import struct

from .. import boot_session_native as abi
from .. import boot_session_demo as demo
from .restore import require

u8, u32, u64, sz = abi.u8, abi.u32, abi.u64, abi.sz
Span, Gop = abi.Span, abi.Gop
M, G = 1 << 20, 1 << 30
PAGE = 16384
BLOCK = 32 * M
STALE = (1 << 63) + 2
SEED = 26006280


class Image(c.Structure):
    _fields_ = [(x, u64) for x in "base end entry code_base code_end".split()]


class Plan(c.Structure):
    _fields_ = ([("image", Image)] +
                [(x, u64) for x in "session load window live_main_end dram_base dram_bytes".split()] +
                [("sizes", u64 * 4), ("display", Gop)] +
                [(x, u32) for x in "tree_size excluded_slots outside_slots grant_count held_count".split()] +
                [("grants", c.POINTER(Span)), ("held", c.POINTER(Span))])


class Map(c.Structure):
    _fields_ = [("session", u64), ("key", u64)] + [
        (x, u32) for x in "size stride version conditions".split()]


class Layout(c.Structure):
    _fields_ = [("observed", abi.Obs)] + [
        (x, u64) for x in "args_offset tree_offset entry_offset low_hold".split()]


class Item(c.Structure):
    _fields_ = [("begin", u64), ("end", u64), ("kind", u32)]


class Scratch(c.Structure):
    _fields_ = [("map", u8 * 65536), ("items", Item * 1024), ("runs", Item * 1024),
                ("allowed", Span * 1024), ("bounds", Span * 512),
                ("holes", u8 * 1024), ("lower", u8 * 1024)]


class Transfer(c.Structure):
    _fields_ = ([("layout", Layout), ("review", abi.Result)] +
                [(k, u64) for k in "bank0 bank1 withheld".split()] +
                [(k, u32) for k in "attempts descriptors count excluded outside length".split()] +
                [("args", u8 * 1152), ("view", u8 * 4096)])


Read = c.CFUNCTYPE(u64, c.c_void_p, c.POINTER(Map), c.POINTER(u8), sz)
Exit = c.CFUNCTYPE(u64, c.c_void_p, u64)


def bind(lib):
    abi.check_abi()
    # This probe comes from compiling the C declarations used by the library itself.
    sizes = lib.host_sizes
    sizes.argtypes, sizes.restype = [c.POINTER(u64)], None
    expected = (u64 * 11)()
    sizes(expected)
    require(list(expected) == [c.sizeof(k) for k in (Image, Plan, Map, Layout, Item, Scratch, Transfer)]
            + [Plan.grants.offset, Scratch.allowed.offset, Transfer.args.offset, Transfer.view.offset],
            "native ABI mismatch")
    replay = lib.o80_transfer_replay
    replay.argtypes = [c.POINTER(Plan), Read, Exit, c.c_void_p, c.POINTER(Scratch), c.POINTER(Transfer)]
    replay.restype = c.c_int
    return replay


def up(n, page=PAGE):
    return (n+page-1)//page*page


def down(n, page=PAGE):
    return n//page*page


def ranges(rows):
    return (Span * len(rows))(*(Span(a, b) for a, b in rows))


def wire(entries, stride):
    return b"".join(struct.pack("<I4xQQQQ", k, a, 0, (b-a)//4096, attr)
                    + bytes([0xa5]) * (stride-40) for k, a, b, attr in entries)


def expected(ceiling, plan, cuts, held):
    """Independent interval algebra. No answers taken from C scratch buffers."""
    m = demo.m
    a, b = plan.load, plan.load + plan.window
    blocked = [*cuts, *held, (plan.display.base, plan.display.base+plan.display.size)]
    if a % BLOCK:
        blocked.append((down(a, BLOCK), a))
    eligible = m.align(m.subtract(ceiling, blocked), PAGE)
    covered = m.intersect(eligible, [(a, b)])
    holes = m.subtract([(a, b)], covered)
    lower = [(up(i, 65536), down(j, 65536)) for i, j in m.intersect(eligible, [(0, a)])
             if down(j, 65536)-up(i, 65536) >= M]
    above = m.total(m.intersect(eligible, [(b, plan.dram_bytes)]))
    return eligible, covered, holes, lower, above


def projected(plan, holes, lower, floor):
    return demo.projection(plan.window, floor, demo.pairs(holes, 64), demo.pairs(lower, 64),
                           dram_base=plan.dram_base, dram_bytes=plan.dram_bytes)


def scenario(replay, oracle, shape, seed, index, source, scratch, out, *, profile=None):
    main = source["main"]
    ceiling = list(source["ceiling"])
    load = main + (shape[0] % BLOCK) + (index % 4) * BLOCK
    stop = ceiling[-1][1] - (0 if not index else seed.randrange(256) * M)
    ceiling[-1] = (main, stop)
    window = down(stop-load, 2*M) if index % 3 == 0 else (6*G if index % 3 == 1 else 2*G)
    sizes = [0] * 4 if not index else [seed.randrange(4*M) for _ in range(4)]
    tree = 32768 if not index else seed.randrange(1024, 65536) * 4
    display = Gop(0x20000000, 32*M, 3200, 2136, 3264, 1, 0)
    if index % 2:
        display = Gop(0x20000000, 32*M, 2136, 3200, 2176, 1, 90)
    # Only a static ceiling. The EFI descriptors below are synthetic; no page is granted on hardware.
    held = []
    if index:
        for _ in range(seed.randrange(5)):
            slot = seed.choice(ceiling[:4])
            start = seed.randrange(slot[0], slot[1] - M)
            held.append((start, start + seed.randrange(1, M)))
    p = Plan(Image(*shape), index+1, load, window, stop, 0, source.get("ram", 12)*G, (u64*4)(*sizes), display,
             tree, 64, 64, len(ceiling), len(held), ranges(ceiling), ranges(held))
    offsets = (u64 * 3)()
    oracle.place_image(shape[0], shape[1], load, tree, p.sizes, offsets)
    used = up(up(shape[1]-shape[0]) + PAGE + tree)
    for size in sizes:
        used = up(used + size)
    require(used == offsets[2], "independent layout size")
    head = up(used+max(BLOCK, window//64))
    frozen = [(1, load, load+head, 8), (7, main, load, 15),
              (7, source["banks"][2][0], source["banks"][2][1], 8)]
    frozen.extend((7, a, b, 8) for a, b in ceiling[:4])
    # At least one descriptor changes on every retry. Stride and order can change as well.
    attempts = (index % 3)+1
    batches = []
    cuts = []
    for lap in range(attempts):
        cuts = [] if not index else [(load + G + lap * 65536, load + G + lap * 65536 + 4096)]
        for _ in range(seed.randrange(6) if index else 0):
            a = seed.randrange(load+head, stop-16*M, 4096)
            cuts.append((a, a + seed.randrange(1, 32)*4096))
        cuts = demo.m.merge(cuts)
        entries = list(frozen)
        entries.extend((7, a, b, 8) for a, b in demo.m.subtract([(load+head, stop)], cuts))
        entries.extend((seed.choice((0, 3, 4, 6, 9, 10, 11)), a, b, 8) for a, b in cuts)
        seed.shuffle(entries)
        stride = seed.choice((40, 48, 64, 96, 128))
        batches.append((wire(entries, stride), stride))

    events = []

    @Read
    def feed(_cookie, meta, data, cap):
        slot = len(events)//2
        if slot >= attempts or len(events) % 2:
            return 1
        blob, stride = batches[slot]
        if len(blob) > cap:
            return 1
        events.append("map")
        meta[0] = Map(index+1, (1 << 40)+slot, len(blob), stride, 1, 127)
        c.memmove(data, blob, len(blob))
        return 0

    @Exit
    def accept(_cookie, key):
        if not len(events) % 2 or key != (1 << 40) + len(events)//2:
            return 1
        events.append("exit")
        return STALE if len(events)//2 < attempts else 0

    if profile is None:
        code = replay(c.byref(p), feed, accept, None, c.byref(scratch), c.byref(out))
    else:
        from .sku_matrix import invoke
        code = invoke(profile, p, source, held, batches, head, feed, accept, scratch, out)
    require(code == 0, f"replay failed at {index}: {code}")
    require(events == ["map", "exit"]*attempts and out.attempts == attempts, "wrong callback order")
    layout = out.layout
    obs = layout.observed
    require((layout.args_offset, layout.tree_offset, obs.top_pa-load) == tuple(offsets)
            and layout.entry_offset == shape[2]-shape[0] and obs.allocation_end == load+head,
            "DarwinBoot placement mismatch")
    legal, covered, holes, lower, above = expected(ceiling, p, cuts, held)
    require(legal == [(r.start, r.end) for r in scratch.allowed[:out.count]], "authorization mismatch")
    require(out.withheld == above and out.excluded == len(holes) and out.outside == len(lower),
            "outside policy")
    detached = bytes(out.view[:out.length])
    require(detached == projected(p, holes, lower, main), "ADT wire disagreement")
    fields = {key: getattr(obs, key) for key in abi.bv.OBS_FIELDS}
    fields["gop"] = {key: getattr(obs.gop, key) for key, _ in Gop._fields_}
    answer, seen, external = abi.bv.review(bytes(out.args), detached, fields, legal)
    require(seen == covered and external == lower and
            all(getattr(out.review, k) == value for k, value in answer.items()),
            "boot argument mismatch")
    require(out.bank0 == demo.m.total(demo.m.intersect(lower, [source["banks"][0]])) and
            all(end <= load for start, end in lower) and out.bank0+out.bank1 == answer["outside"],
            "unexpected outside offer")
    return dict(attempts=attempts, load_offset=load-main, head=head, window=window, used=used,
                main=answer["actual"], bank0=out.bank0, bank1_lower=out.bank1,
                upper_withheld=out.withheld, total=answer["actual"]+answer["outside"])


def compare(lib, oracle, shape, count=384):
    source = demo.mu.policy()
    gen = random.Random(SEED)
    op, scratch, out = bind(lib), Scratch(), Transfer()
    rows = [scenario(op, oracle, shape, gen, i, source, scratch, out) for i in range(count)]
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    require(rows[0]["total"] == max(r["total"] for r in rows), "unexplained capacity gain")
    return dict(synthetic=True, trials=count, seed=SEED, maps=sum(r["attempts"] for r in rows),
                first=rows[0], trace_sha256=digest, bank2_offered=0, real_memory_bytes=None)
