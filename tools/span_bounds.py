"""Read-only O80 window geometry on the locked *static* source envelope.

Never picks a boot address, allocates RAM, writes an ADT or amends any input.
All counters, projections and possible offsets are synthetic host diagnostics.
"""

from __future__ import annotations
import argparse
from collections import Counter
import ctypes as c
import json
import struct

if __package__:
    from . import bank_budget as b, boot_table_oracle as oracle
    from . import outside_native as low, boot_session_native as boot
else:
    import bank_budget as b, boot_table_oracle as oracle
    import outside_native as low, boot_session_native as boot
m, w, rec, need = b.m, b.w, b.rec, b.need
G, M, TOP = b.G, b.M, m.MAX
ALIGN, STEP, BLOCK = 16384, 2 * M, 32 * M
OUT = b.OUT
SAFE = dict(
    **b.BLOCKED,
    actual_offset_bytes=None,
    actual_window_bytes=None,
    device_modified=False,
    maps_emitted=False,
    source_maps_modified=False,
    live_fdt_seen=False,
)
INPUT = (
    "page_bytes dram_base dram_bytes run_base run_bytes window_base requested_bytes layout_bytes"
).split()
OUTPUT = ("bounded_bytes trimmed_bytes head_bytes low_hold_bytes").split()


class Request(c.Structure):
    _fields_ = [(key, c.c_uint64) for key in INPUT]


class Bound(c.Structure):
    _fields_ = [(key, c.c_uint64) for key in OUTPUT]


def bounds(fields):
    need(
        type(fields) is tuple
        and len(fields) == 8
        and all(type(n) is int and 0 <= n <= TOP for n in fields),
        "E_INTEGER",
    )
    p, low_addr, span, begin, extent, start, requested, used = fields
    need(p in (4096, 16384), "E_PAGE")
    end = low_addr + span
    stop = begin + extent
    need(span and end <= TOP and low_addr % p == end % p == 0, "E_DRAM")
    need(
        start
        and low_addr <= begin <= start < stop <= end
        and begin % 4096 == stop % 4096 == start % ALIGN == 0,
        "E_RUN",
    )
    need(boot.bv.window_size(requested) and start + requested <= TOP, "E_SIZE")
    slots = min(requested, end - start) // STEP
    chosen = slots * STEP
    need(boot.bv.window_size(chosen), "E_SIZE")
    head = ((used + max(chosen // 64, BLOCK) + ALIGN - 1) // ALIGN) * ALIGN
    need(
        0 < used <= chosen - BLOCK
        and (start + used) % ALIGN == 0
        and head <= chosen
        and start + head <= stop,
        "E_LAYOUT",
    )
    twig = (p // 8) * p
    return chosen, requested - chosen, head, min(start % twig, start - low_addr)


def bind(lib):
    fn = lib.jh_span_bound
    fn.argtypes = [c.POINTER(Request), c.POINTER(Bound)]
    fn.restype = c.c_int
    return fn


def call(fn, fields, wanted):
    src = Request(*fields)
    dst = Bound(*([0xFFFF] * 4))
    before = bytes(src)
    rc = fn(c.byref(src), c.byref(dst))
    expect = (0,) * 4 if wanted is None else wanted
    need(
        (rc == 0) == (wanted is not None)
        and bytes(src) == before
        and tuple(getattr(dst, key) for key in OUTPUT) == expect,
        "E_C_SPAN",
    )
    return rc


def controls():
    seed = (ALIGN, 0, 12 * G, 4 * G, 8 * G, 4 * G, 8 * G, 128 * M)
    yield seed, True
    for index, values in (
        (0, (0, 1, 65536)),
        (1, (1, TOP - ALIGN + 1)),
        (2, (0, TOP, 4 * G)),
        (3, (4 * G + 4096, 4 * G - 1)),
        (4, (0, TOP, 8 * G + 4096, 128 * M)),
        (5, (0, 4 * G - ALIGN, 4 * G + 4096, 12 * G - ALIGN, 12 * G)),
        (6, (0, STEP, 256 * M - 1, 4 * G + 1, 16 * G + STEP, TOP)),
        (7, (0, 1, 8 * G, TOP, 8 * G - 64 * M)),
    ):
        for n in values:
            yield seed[:index] + (n,) + seed[index + 1 :], False
    for requested in (256 * M, 4 * G, 8 * G, 16 * G):
        yield seed[:6] + (requested, 128 * M), True
    # At 8 GiB the 128 MiB layout needs another 128 MiB. At 8000 MiB it needs 125 MiB.
    for span, minimum in ((8 * G, 256 * M), (8000 * M, 253 * M)):
        for n in (minimum - 4096, minimum):
            yield seed[:4] + (n, seed[5], span, seed[7]), n == minimum
    for room in (256 * M - ALIGN, 256 * M, 256 * M + ALIGN):
        yield (ALIGN, 0, 12 * G, 4 * G, 8 * G, 12 * G - room, 8 * G, 128 * M), room >= 256 * M
    # Valid inputs close to UINT64_MAX, then a request overflowing the address type.
    high = (1 << 64) - 4 * G
    yield (4096, high, G, high, G, high, 512 * M, 128 * M), True
    yield (4096, high, G, high, G, high, 4 * G, 128 * M), False


def check_controls(lib):
    fn = bind(lib)
    need(c.sizeof(Request) == 64 and c.sizeof(Bound) == 32, "E_ABI")
    counts = Counter()
    for fields, valid in controls():
        try:
            wanted = bounds(fields)
        except ValueError:
            wanted = None
        need(valid == (wanted is not None), "E_CONTROL")
        call(fn, fields, wanted)
        counts["accepted" if valid else "rejected"] += 1
    out = Bound(*([1] * 4))
    need(fn(None, c.byref(out)) != 0 and not any(bytes(out)) and fn(None, None) != 0, "E_C_NULL")
    return dict(counts, null_controls=2, differences=0)


def context():
    src, p, bank0, main, _ = b.basis()
    begin, last = main[0]
    dram = p["banks"][1][1]
    need(begin % BLOCK == dram % BLOCK == 0 and 0 < dram - last < ALIGN, "E_CEILING")
    (display,) = [row for row in src["descriptor_table"] if row["name"] == "Display Reserved"]
    need(
        2 * M <= display["end"] - display["start"]
        and not m.intersect([(display["start"], display["end"])], bank0 + main),
        "E_SCREEN",
    )
    offered = bank0 + main
    tables = [(a, z, 7, 8, "diagnostic-only") for a, z in offered]
    default = w.auto_size(offered, 256 * M)
    need(default == dram - begin, "E_AUTOSPAN")
    return dict(
        begin=begin,
        stop=last,
        limit=dram,
        low=bank0,
        rows=tables,
        auto=default,
        gop=dict(
            base=display["start"],
            size=display["end"] - display["start"],
            width=3200,
            height=2136,
            pixels_per_line=3264,
            format=1,
            rotation=0,
        ),
    )


def vector(ctx, page, offset):
    need(
        type(page) is int
        and page in m.PAGES
        and type(offset) is int
        and 0 <= offset < BLOCK
        and offset % page == 0,
        "E_OFFSET",
    )
    start = ctx["begin"]
    return (page, 0, ctx["limit"], start, ctx["stop"] - start, start + offset, ctx["auto"], 128 * M)


def handoff(ctx, page, base, size, head, holes, outside, cap, fns):
    """Only ephemeral, redacted scalars and mock projections; no physical pointers."""
    va = 0xFFFFFE0000000000 + base % BLOCK
    gop = ctx["gop"]
    raw = bytearray(boot.bv.ARG_LEN)
    struct.pack_into("<HHI4Q", raw, 0, 2, 2, 0, va, base, size, base + 128 * M)
    struct.pack_into("<6Q", raw, 40, gop["base"], 1, 3264 * 4, 3200, 2136, 32)
    struct.pack_into("<QI", raw, 96, va + 20 * M + ALIGN, 32768)
    struct.pack_into("<Q", raw, 1144, size - m.total(holes))
    view = boot.d.projection(
        size,
        ctx["begin"],
        boot.d.pairs(holes, 64),
        boot.d.pairs(outside, cap),
        dram_bytes=ctx["limit"],
    )
    obs = dict(
        page_size=page,
        kernel_va=va,
        kernel_end_va=va + 20 * M - 8,
        kernel_pa=base,
        top_pa=base + 128 * M,
        tree_length=32768,
        excluded_slots=64,
        outside_slots=cap,
        gop=gop,
        dram_base=0,
        dram_bytes=ctx["limit"],
        expected_window=size,
        main_start=ctx["begin"],
        main_end=ctx["limit"],
        low_end=3 * G,
        allocation_end=base + head,
        automatic=0,
    )
    allowed = m.align(ctx["low"] + [(ctx["begin"], ctx["stop"])], page)
    inputs = (bytes(raw), view, obs, allowed)
    decoded, kept, ext = boot.bv.review(*inputs)
    need(decoded["head"] == head and outside == ext, "E_PROJECTION")
    if fns:
        need(boot.run_functions(fns, inputs, Counter(), "span") == 0, "E_NATIVE_HANDOFF")
    return kept


def one(ctx, fields, cap, host=None):
    p, _, limit, begin, _, base, auto, _ = fields
    need(type(cap) is int and cap in (4, 64), "E_SLOTS")
    result = bounds(fields)
    size, trim, head, held = result
    off = base - begin
    rows = ctx["rows"]
    need(
        0 <= off < BLOCK
        and base + size <= limit
        and (not trim or base + size + STEP > limit)
        and oracle.bs.candidate(rows, off, size, head, begin) == base,
        "E_RANK",
    )
    # Rerank on the exact same pre-allocation descriptors. No release is modeled.
    holes = b.tables.exclusions(rows, base, size, 64)
    wire = b.tables.outside(rows, base, size, cap)
    if host:
        need(
            oracle.compare(host["tables"], rows, base, size, head, off, begin, 256 * M, 64, cap)
            == 0,
            "E_LOADER",
        )
    window = handoff(ctx, p, base, size, head, holes, wire, cap, host["boot"] if host else ())
    # The upper suffix of the last partial twig remains held. An outside
    # descriptor above the window stays outside the low-only XNU path.
    keep = [(base - held, base)] if held else []
    counts, below = low.xo.model(p, base, (0, limit), True, wire, keep)
    need(m.intersect(below, ctx["low"]) == ctx["low"], "E_LOW_LOSS")
    need(
        not m.intersect(below, window)
        and not m.subtract([*below, *window], ctx["low"] + [(begin, ctx["stop"])]),
        "E_GRANT",
    )
    try:
        low.xo.model(p, base, (0, limit), True, wire, [])
        direct = True
    except ValueError as err:
        need(str(err) == "E_OUTSIDE_APERTURE", "E_PREVIOUS")
        direct = False
    if host:
        # Zero adopted pages. A candidate capacity never becomes a managed-page claim.
        trace = low.case(p, wire, [], counts["eligible_bytes"], pa=base, dram=(0, limit), kept=keep)
        for fn in host["outside"]:
            low.exercise_one(fn, "offset", trace, True)
    # Closed-form independent check for this exact five-run geometry.
    twig = p * (p // 8)
    prefix = off // twig * twig if cap == 64 else 0
    top = min(base + size, ctx["stop"] // p * p)
    before = m.total(window) + m.total(below)
    need(before == top - base + m.total(ctx["low"]) + prefix, "E_IDENTITY")
    post = m.total(m.subtract([*window, *below], [(base, base + head)]))
    need(before - post == head and post > 0, "E_HEAD")
    return dict(
        before=before,
        after=post,
        trimmed=trim,
        held=counts["held_or_disabled_bytes"],
        aperture_rejected=not direct,
        carried_prefix=prefix,
    )


def analyze(host=None):
    ctx = context()
    pages = {}
    projections = 0
    for p in m.PAGES:
        groups = {4: [], 64: []}
        excluded = 0
        for off in range(0, BLOCK, p):
            fields = vector(ctx, p, off)
            if off % ALIGN:
                try:
                    bounds(fields)
                except ValueError as err:
                    need(str(err) == "E_RUN", "E_ALIGNMENT")
                else:
                    raise ValueError("E_ALIGNMENT_ACCEPTED")
                if host:
                    for fn in host["span"]:
                        call(fn, fields, None)
                excluded += 1
                continue
            if host:
                for fn in host["span"]:
                    call(fn, fields, bounds(fields))
            for cap in groups:
                groups[cap].append(one(ctx, fields, cap, host))
                projections += 1
        tables = {}
        for cap, group in groups.items():
            high = max(r["before"] for r in group)
            need(
                high == m.total(m.align(ctx["low"] + [(ctx["begin"], ctx["stop"])], p)),
                "E_STATIC_LIMIT",
            )
            tables[str(cap)] = dict(
                base_in_dram_count=sum(not r["trimmed"] for r in group),
                original_low_aperture_rejections=sum(r["aperture_rejected"] for r in group),
                largest_trim_bytes=max(r["trimmed"] for r in group),
                largest_prefix_bytes=max(r["carried_prefix"] for r in group),
                largest_reserved_from_table_bytes=max(r["held"] for r in group),
                minimum_before_head=b.volume(min(r["before"] for r in group)),
                maximum_before_head=b.volume(high),
                minimum_after_head=b.volume(min(r["after"] for r in group)),
                maximum_after_head=b.volume(max(r["after"] for r in group)),
                losses_bytes={
                    str(n): count
                    for n, count in sorted(Counter(high - r["before"] for r in group).items())
                },
            )
        pages[str(p)] = dict(
            possible=BLOCK // p, misaligned=excluded, aligned=len(groups[64]), tables=tables
        )
    return dict(
        pages=pages,
        geometries=projections,
        layout_bytes=128 * M,
        static_low_bytes=m.total(ctx["low"]),
        automatic_window_bytes=ctx["auto"],
        different_results=0,
    )


def native():
    if __package__:
        from . import uefi_objects as u, host_board as board, kernel_memory as km
    else:
        import uefi_objects as u, host_board as board, kernel_memory as km
    _, names = board.verify_artifacts()
    obj = u.verify_local()
    need("jh_span_bound" in names, "E_MISSING")
    # Bind the interpretation to the audited loader and the memory-only patch.
    upstream = rec.parse_json(rec.read_bytes(b.ROOT / "reports/kernel-memory/sources.json"))
    need(upstream["rejected_slots"] == [146], "E_MEMORY_AUDIT")
    record = next(
        r
        for r in json.loads((b.ROOT / "repo-lock.json").read_text("utf8"))
        if r["slug"] == u.D and r["resolved_sha"] == u.DB
    )
    path = "DarwinBootPkg/Driver/DarwinBoot.c"
    src = rec.read_bytes(b.ROOT / "refs" / u.D / u.DB / path)
    need(
        rec.digest(src) == record["files"][path]
        and b"#define BLOCK_SIZE   SIZE_32MB" in src
        and b"Kernel->Base & (BLOCK_SIZE - 1)" in src
        and b"DARWIN_WINDOW_RESERVE (WindowSize)" in src,
        "E_WINDOW_SOURCE",
    )
    _, _, patches, _ = km.ordered_inputs()
    text = patches[146]
    need(
        "end > gPhysBase" in text
        and "if (high > gPhysBase)" in text
        and "arm_vm_outside_add" in text
        and "darwinboot-memory-outside-kept" in text,
        "E_OUTSIDE_SOURCE",
    )
    lib = c.CDLL(str(u.BUILD / "X64/compare.dll"))
    fn = lib.jh_darwin_tables
    fn.argtypes = [
        c.POINTER(oracle.Desc),
        c.c_size_t,
        c.POINTER(oracle.U),
        c.POINTER(oracle.U),
        c.POINTER(c.c_uint8),
        c.POINTER(c.c_uint8),
    ]
    fn.restype = c.c_int
    libs = tuple(board.libraries())
    host = dict(
        tables=fn,
        span=[bind(d) for d in libs],
        boot=[boot.bind(d) for d in libs],
        outside=[low.bind(d) for d in libs],
    )
    need(len(host["span"]) == 2, "E_DLL")
    check = [check_controls(d) for d in libs]
    need(check[0] == check[1], "E_COMPILER")
    return dict(
        **SAFE,
        status="host-verified",
        data=analyze(host),
        controls=check[0],
        loader_sha256=rec.digest(src),
        low_policy_sha256=rec.digest(text.encode("utf8")),
        object_sha256=obj["objects"]["JinghuSpan"]["sha256"],
        on_host=board.VENDORS,
        header_dll_sha256=obj["host_dll_sha256"],
        board_dll_sha256={
            v: rec.digest((board.BUILD / (v + ".dll")).read_bytes()) for v in board.VENDORS
        },
    )


def display(result):
    info = result["data"]
    lines = [
        "# 内核起点偏移和内存窗口边界",
        "",
        "基于固定源码区间的合成运算。未观测内核实际偏移，未加载目标系统。"
        "将内核虚拟起点在 32 MiB 内的余数作为变量，先检查对齐，再分别用 4 和 64 个窗外槽复算。"
        "保留全部 Bank0 四段，拒绝高位 Bank2，不增加授权内存。",
        "",
        "|页长|页对齐余数|本地对齐拒绝|可检查余数|未收缩时满足主区上界|",
        "|---|---:|---:|---:|---:|",
    ]
    for page, vals in info["pages"].items():
        lines.append(
            f'|{int(page)//1024} KiB|{vals["possible"]}|{vals["misaligned"]}|{vals["aligned"]}|{vals["tables"]["64"]["base_in_dram_count"]}|'
        )
    lines.extend(
        [
            "",
            "下表均为 GiB。只计算首段已被静态区间覆盖的几何情形。首段用 128 MiB 假设载荷加上对应的早期预留。"
            "扣完首段后的列仍未计入所有动态占用和运行期开销，不能解读成开机剩余内存。",
            "",
            "|页长|窗外槽|扣首段前最小值|最大值|扣首段后最小值|最大值|原低区覆盖不完整次数|",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for page, vals in info["pages"].items():
        for k, row in vals["tables"].items():
            values = [
                row[direction + "_" + when + "_head"]["GiB"]
                for when in ("before", "after")
                for direction in ("minimum", "maximum")
            ]
            lines.append(
                f"|{int(page)//1024} KiB|{k}|"
                + "|".join(values)
                + f'|{row["original_low_aperture_rejections"]}|'
            )
    lines += [
        "",
        f'合计 {info["geometries"]:,} 组几何核对。'
        + (
            "使用本地两套 C 库及 DarwinBoot 头文件复算。"
            if result["status"] == "host-verified"
            else "使用独立 Python 模型。"
        )
        + "不含实机固件、实际内核链接或物理页接管。",
        "",
        "[计算方法和约束](../../../docs/span-bounds.md) · [静态上限](sources.md) · [动态池](../dynamic/pools/summary.md)",
        "",
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", action="store_true")
    flag = parser.parse_args().native
    name = "offset-native" if flag else "offset"
    rec.publish(OUT, name, dict(**SAFE, status="incomplete"), "# 本轮尚未完成\n")
    out = native() if flag else dict(**SAFE, status="synthetic-only", data=analyze())
    rec.publish(OUT, name, out, display(out))
    print(name, out["data"]["geometries"])


if __name__ == "__main__":
    main()
