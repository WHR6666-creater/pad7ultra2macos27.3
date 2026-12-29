"""Small, bounded ABI test vectors for the board functions with no external imports."""

import ctypes as c
import random, struct

if __package__:
    from . import span_bounds as span
    from . import arm_program as p, mu_dynamic as sim, uefi_compare as comp
    from . import arm_ufs_cases as ufs, arm_pps_cases as power
else:
    import span_bounds as span
    import arm_program as p, mu_dynamic as sim, uefi_compare as comp
    import arm_ufs_cases as ufs, arm_pps_cases as power
guard = p.guard
M, G = sim.M, sim.G
U = p.integer.U64
REC = struct.Struct("<QQI4x")
Q = c.c_uint64
D = c.c_uint32
P = c.c_void_p
SIGNATURES = {
    "jh_span_bound": [P, P],
    "jh_plan": [P, Q, D, P, Q, P],
    "jh_dynamic_validate": [P, P, P, Q, P, Q, D, D, P],
    "jh_gop_validate": [P, P],
    "jh_log_read": [P, Q, P, Q, P],
    "jh_platform_check": [P, P, Q],
    "jh_scan_series": [P, D, D, P],
}


def case(call, lib, name, *args):
    fn = getattr(lib, name)
    fn.argtypes = SIGNATURES[name]
    fn.restype = D
    converted = []
    for t, arg in zip(fn.argtypes, args, strict=True):
        if type(arg) is int:
            guard(t is not P or arg == 0, "non_null_numeric")
            converted.append(arg)
        else:
            guard(type(arg) in (bytes, bytearray) and t is P and 0 < len(arg) <= 65536, "buffer")
            converted.append((c.c_uint8 * len(arg)).from_buffer_copy(arg))
    expected = fn(*converted)
    result = call(name, *args)
    guard(result == expected, "return_" + name + f"_{result}_{expected}")
    for a, b in zip(args, converted):
        if type(a) in (bytes, bytearray):
            guard(bytes(a) == bytes(b), "payload_" + name)
    return result


def out(length):
    return bytearray([165]) * length


def memory(call, lib):
    p = sim.policy()
    base = [(*row, i) for i, row in enumerate(p["banks"])]
    base += [(a, b, 3) for a, b in p["ceiling"]]
    # Bank2 declared conventional deliberately. The board still never counts it.
    base.append((*p["banks"][2], 3))
    samples = 0
    rejected = 0
    rng = random.Random(0x0B8001)
    for pg in (4096, 16384):
        for i in range(32):
            items = base.copy()
            for j in range(i % 5):
                a, b = rng.choice(p["ceiling"])
                at = rng.randint(a, b - 1)
                items.append((at, min(b, at + rng.randint(1, 12 * pg)), 5))
            if i % 3 == 0:
                items.append(items[3])
            rng.shuffle(items)
            buf = out(18 * REC.size)
            used = out(8)
            raw = b"".join(REC.pack(*q) for q in items)
            status = case(call, lib, "jh_plan", raw, len(items), pg, buf, 18, used)
            n = int.from_bytes(used, "little")
            actual = list(REC.iter_unpack(buf[: n * REC.size]))
            ignored = [(a, b) for a, b, k in items if k == 5]
            want = []
            for j, bank in enumerate(p["banks"][:2]):
                spans = sim.m.intersect(p["ceiling"], [bank])
                want.extend((a, b, j) for a, b in sim.m.align(sim.m.subtract(spans, ignored), pg))
            guard(status == 0 and actual == want, "interval_result")
            if not i:
                guard(
                    sum(b - a for a, b, _ in actual) == {4096: 9994428416, 16384: 9994420224}[pg],
                    "size",
                )
            samples += 1
        for extra, cap, want in [
            ([(0, 1, 3), (0, 1, 4)], 18, 2),
            ([(1, 0, 0)], 18, 1),
            ([], 1, 3),
            ([(1, 2, 1)], 18, 2),
            ([(0, 16, 9)], 18, 1),
        ]:
            data = base + extra
            raw = b"".join(REC.pack(*q) for q in data)
            used = out(8)
            rc = case(call, lib, "jh_plan", raw, len(data), pg, out(18 * REC.size), cap, used)
            guard(rc == want and not any(used), "interval_reject")
            rejected += 1
        # Only quarantined addresses remain.
        raw = REC.pack(*p["banks"][2], 2) + REC.pack(*p["banks"][2], 3)
        guard(case(call, lib, "jh_plan", raw, 2, pg, out(24), 1, out(8)) == 4, "bank2")
        rejected += 1
    return dict(accepted=samples, rejected=rejected)


def pairs(rows):
    return b"".join(struct.pack("<QQ", *x) for x in rows)


def dynamic(call, lib):
    policy = sim.policy()
    raw = pairs(policy["banks"]) + struct.pack("<Q", policy["main"])
    valid = corrupt = 0
    for sample in sim.cases():
        payload = sim.fixture(policy, sample)
        s = sim.geometry(policy, payload[0])
        fixed = pairs(s["fixed"])
        handoff = sim.observation(policy, *payload)["wire"]
        for page in (4096, 16384):
            args = [
                raw,
                pairs(s["banks"]),
                fixed or 0,
                len(s["fixed"]),
                handoff,
                len(handoff),
                7,
                page,
                out(8),
            ]
            guard(
                case(call, lib, "jh_dynamic_validate", *args) == 0
                and int.from_bytes(args[-1], "little") == s["values"][0] // page * page,
                "dynamic_ceiling",
            )
            valid += 1
            for item, val, want in (
                (6, 3, 2),
                (7, 8192, 1),
                (1, bytes(48), 3),
                (5, 31, 1),
                (4, bytes(32), 5),
            ):
                bad = list(args)
                bad[-1] = out(8)
                bad[item] = val
                guard(
                    case(call, lib, "jh_dynamic_validate", *bad) == want and not any(bad[-1]),
                    "dynamic_reject",
                )
                corrupt += 1
    return dict(accepted=valid, rejected=corrupt)


def display(call, lib):
    accepted = rejected = 0
    for i, (arg, present, n) in enumerate(comp.modes()):
        if i > 60 and i % 19 != 0:
            continue
        data = struct.pack("<QQ5I4x", *arg)
        dst = out(32)
        result = case(call, lib, "jh_gop_validate", data, dst)
        if result:
            guard(not any(dst), "gop_clear")
            rejected += 1
        else:
            base, capacity, w, h, pitch, fmt, rotation = arg
            if rotation % 180:
                w, h = h, w
            guard(
                struct.unpack("<QQQII", dst)
                == (4 * pitch, 4 * pitch * arg[3], base + capacity, w, h),
                "stride",
            )
            accepted += 1
    scan = 0
    for hz in (0, 60, 90, 120, 119):
        for mode in range(7):
            ticks = [(i * 10**9 // (hz or 60), i + 1, i + 100) for i in range(15)]
            if mode == 1:
                ticks.insert(3, ticks[2])
            if mode == 2:
                del ticks[2]
            if mode == 3:
                ticks.reverse()
            if mode == 4:
                ticks[4] = (ticks[4][0], 5, 103)
            if mode == 5:
                ticks[5] = (ticks[5][0] + 3000000, 6, 105)
            if mode == 6:
                ticks = ticks[:1]
            raw = b"".join(struct.pack("<QII", *t) for t in ticks)
            case(call, lib, "jh_scan_series", raw, len(ticks), hz, out(48))
            scan += 1
    return dict(valid_modes=accepted, invalid_modes=rejected, scan_samples=scan)


def platform(call, lib):
    data = p.host.r.parse_json((sim.ROOT / "reports/platform.json").read_bytes())
    gic = data["gic"]
    ids = data["mpidr"]
    ppi = data["ppi"][2]
    config = struct.pack(
        "<15QI4x", *ids, *gic["distributor"], *gic["redistributors"], gic["stride"], ppi
    )
    cpus = 0
    for i in range(10):
        ordered = ids[i:] + ids[:i]
        good = b"".join(struct.pack("<QQQIII4x", q, 1, 9, 38400000, ppi + 16, 1) for q in ordered)
        for raw, n, want in ((good, 10, 1), (good, 9, 0), (good[:40] * 2 + good[80:], 10, 0)):
            guard(case(call, lib, "jh_platform_check", config, raw, n) == want, "cpu")
            cpus += 1
    logs = 0
    for size in range(1, 33):
        body = bytes(range(size))
        for pos in (0, size // 2, size - 1, size):
            content = struct.pack("<III", 0x43474244, pos, size) + body
            buf = out(size)
            n = out(8)
            ok = case(call, lib, "jh_log_read", content, len(content), buf, size, n)
            guard(
                ok == (pos < size)
                and int.from_bytes(n, "little") == size * ok
                and (not ok or buf == body[pos:] + body[:pos]),
                "log",
            )
            logs += 1
    return dict(cpu=cpus, logs=logs)


def window(call, lib):
    ctx = span.context()
    checks = list(span.controls())
    for page in (4096, 16384):
        for multiple in range(17):
            center = 2 * M * multiple
            for offset in (center - page, center, center + page):
                if 0 <= offset < 32 * M:
                    fields = span.vector(ctx, page, offset)
                    checks.append((fields, offset % span.ALIGN == 0))
    good = 0
    for values, valid in checks:
        wanted = span.bounds(values) if valid else (0, 0, 0, 0)
        dst = out(32)
        status = case(call, lib, "jh_span_bound", struct.pack("<8Q", *values), dst)
        guard((status == 0) == valid and struct.unpack("<4Q", dst) == wanted, "span_result")
        good += int(valid)
    dst = out(32)
    guard(case(call, lib, "jh_span_bound", 0, dst) != 0 and not any(dst), "span_null")
    guard(case(call, lib, "jh_span_bound", 0, 0) != 0, "span_null_dst")
    return dict(in_bounds=good, rejected=len(checks) - good + 2)


def run(board, lib):
    comparisons = {}
    checks = [memory, window, display, platform]
    if "Dynamic" in board.images:
        checks.append(dynamic)
    for fn in checks:
        comparisons[fn.__name__] = fn(board.call, lib)
    comparisons["power"] = power.run(board.call, lib)
    if "Ufs" in board.images:
        comparisons["ufs"] = ufs.run(board.call, lib)
    return dict(comparisons=comparisons, **board.summary())
