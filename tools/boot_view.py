"""Strict DarwinBoot handoff projection and independent ARM64 boot_args reader.

Only detached, bounded, deidentified records are handled. No pointer is dereferenced.
"""

import struct

if __package__:
    from . import gop, window as w
else:
    import gop, window as w

m, M, G, B = w.m, w.M, w.G, w.BLOCK
check = m.need
PREFIX = b"darwinboot-memory-"
FIELDS = tuple(PREFIX + k for k in (b"size", b"floor", b"excluded", b"outside")) + (
    b"dram-base",
    b"dram-size",
)
GRANULE = 16384
ARG_LEN = 1152
SLOTS = 64


def uint(val, code):
    check(type(val) is int and 0 <= val <= m.MAX, code)
    return val


def window_size(n):
    return 256 * M <= n <= 16 * G and n % (2 * M) == 0


def parse_projection(data, *, with_dram=False):
    """Exactly root and chosen with six handoff fields. Reject arbitrary ADTs."""
    check(type(data) is bytes and 0 < len(data) <= 4096, "E_PROJECT_LENGTH")
    pos = 0

    def take(n):
        nonlocal pos
        check(0 < n <= len(data) - pos, "E_PROJECT_EOF")
        pos += n
        return data[pos - n : pos]

    for name, keys, child in ((b"device-tree", (), 1), (b"chosen", FIELDS, 0)):
        props = {}
        count, nodes = struct.unpack("<II", take(8))
        check((count, nodes) == (1 + len(keys), child), "E_PROJECT_GRAPH")
        for _ in range(count):
            raw, size = struct.unpack("<32sI", take(36))
            key, sep, rest = raw.partition(b"\0")
            check(
                sep and not any(rest) and key in (*keys, b"name") and key not in props,
                "E_PROJECT_KEY",
            )
            props[key] = take(size)
            if size % 4:
                check(not any(take((-size) % 4)), "E_PROJECT_PADDING")
        check(props.get(b"name") == name + b"\0", "E_PROJECT_NODE")
    check(pos == len(data), "E_PROJECT_TRAILING")
    size, floor, ex, out, base, capacity = (props[k] for k in FIELDS)
    check(len(size) == len(floor) == len(base) == len(capacity) == 8, "E_PROJECT_SCALAR")
    config, minimum = struct.unpack("<QQ", size + floor)
    check(window_size(config), "E_CONFIG")
    if with_dram:
        return config, minimum, ex, out, *struct.unpack("<QQ", base + capacity)
    return config, minimum, ex, out


def rows(data, lo, hi, page, *, outside=False):
    check(
        isinstance(data, bytes) and 16 <= len(data) <= SLOTS * 16 and len(data) % 16 == 0,
        "E_TABLE_LEN",
    )
    cursor = lo
    spans = []
    padding = False
    for start, size in struct.iter_unpack("<QQ", data):
        if start == size == 0:
            padding = True
            continue
        check(
            not padding
            and size
            and cursor <= start < start + size <= hi
            and not (start % page or size % page),
            "E_TABLE_SPAN",
        )
        if outside:
            check(start % 65536 == size % 65536 == 0 and size >= M, "E_OUTSIDE_SIZE")
        cursor = start + size
        spans.append((start, cursor))
    return spans


OBS_FIELDS = (
    "kernel_va",
    "kernel_end_va",
    "kernel_pa",
    "top_pa",
    "allocation_end",
    "low_end",
    "main_start",
    "main_end",
    "expected_window",
    "dram_base",
    "dram_bytes",
    "page_size",
    "tree_length",
    "automatic",
    "excluded_slots",
    "outside_slots",
)


def review(args, view, obs, allowed):
    """Compare independently decoded records to upstream observations. Zero grants."""
    check(
        type(args) is bytes
        and len(args) == ARG_LEN
        and type(obs) is dict
        and set(obs) == set(OBS_FIELDS) | {"gop"},
        "E_ARGS",
    )
    for field in OBS_FIELDS:
        uint(obs[field], "E_OBS_UINT")
    page = obs["page_size"]
    low, begin, end = (obs[k] for k in ("low_end", "main_start", "main_end"))
    check(page in m.PAGES and obs["automatic"] in (0, 1) and 0 < low <= begin < end, "E_BOUNDS")
    check(
        type(allowed) is list
        and 1 <= len(allowed) <= 1024
        and m.merge(allowed) == allowed
        and all(
            a % page == b % page == 0 and (b <= low or begin <= a < b <= end) for a, b in allowed
        ),
        "E_ALLOWED",
    )
    check(
        struct.unpack_from("<HHI", args) == (2, 2, 0) and not any(args[88:96] + args[1132:1144]),
        "E_ABI",
    )
    check(not any(args[108:1132]), "E_REDACTION_REQUIRED")
    va, pa, size, top = struct.unpack_from("<4Q", args, 8)
    check(
        va
        and va == obs["kernel_va"]
        and pa == obs["kernel_pa"]
        and top == obs["top_pa"]
        and size == obs["expected_window"]
        and window_size(size)
        and va + size <= m.MAX
        and begin <= pa < top <= pa + size - B
        and pa + size <= end
        and pa % B == va % B
        and pa % GRANULE == top % GRANULE == 0,
        "E_WINDOW",
    )
    head = w.round_up(top - pa + max(size // 64, B), GRANULE)
    check(
        head <= size
        and pa + head == obs["allocation_end"]
        and not m.subtract([(pa, pa + head)], allowed),
        "E_HEAD",
    )
    tree, tree_length = struct.unpack_from("<QI", args, 96)
    k_end = obs["kernel_end_va"]
    check(
        va < k_end <= va + (top - pa)
        and len(view) <= tree_length == obs["tree_length"] <= 2 * M
        and tree_length % 4 == 0
        and tree == w.round_up(k_end, GRANULE) + GRANULE
        and pa + (tree - va) + tree_length <= top,
        "E_TREE",
    )
    v = obs["gop"]
    layout = gop.validate(v)
    check(
        v["format"] == 1
        and sorted([v["height"], v["width"]]) == [2136, 3200]
        and struct.unpack_from("<6Q", args, 40)
        == (v["base"], 1, layout["pitch_bytes"], v["width"], v["height"], 32)
        and not m.intersect([(v["base"], layout["end_exclusive"])], allowed),
        "E_VIDEO",
    )
    config, floor, ex, out, dram, capacity = parse_projection(view, with_dram=True)
    check(
        dram == obs["dram_base"]
        and capacity == obs["dram_bytes"]
        and dram <= pa
        and pa + size <= dram + capacity <= m.MAX
        and dram % page == capacity % page == 0,
        "E_DRAM_VIEW",
    )
    check(
        len(ex) == 16 * obs["excluded_slots"] and len(out) == 16 * obs["outside_slots"],
        "E_TABLE_LAYOUT",
    )
    check((obs["automatic"] or config == size) and floor <= pa, "E_FLOOR_OR_CONFIG")
    holes = rows(ex, pa, pa + size, 4096)
    outside = rows(out, 0, end, page, outside=True)
    check(not m.intersect(outside, [(pa, pa + size)]), "E_OUTSIDE_OVERLAP")
    retained = m.align(m.subtract([(pa, pa + size)], holes), page)
    check(
        not m.intersect(holes, [(pa, pa + head)])
        and not m.subtract([*retained, *outside], allowed),
        "E_RETAINED_CONFLICT",
    )
    actual = size - m.total(holes)
    check(struct.unpack_from("<Q", args, 1144)[0] == actual, "E_ACTUAL")
    return (
        dict(
            window=size,
            excluded=m.total(holes),
            actual=actual,
            whole_page_bytes=m.total(retained),
            outside=m.total(outside),
            head=head,
            tree_pa=pa + tree - va,
            video_bytes=layout["required_bytes"],
        ),
        retained,
        outside,
    )
