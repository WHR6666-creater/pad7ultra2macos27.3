"""Compare unmodified DarwinBoot headers with board routines on synthetic x64 samples."""

import ctypes as c, random

if __package__:
    from . import boot_table_oracle as table, mu_dynamic_native as mu
else:
    import boot_table_oracle as table, mu_dynamic_native as mu
U = c.c_uint32
L = c.c_uint64
B = c.c_uint8
P = c.POINTER
TOP = (1 << 64) - 1


class Mode(c.Structure):
    _fields_ = [("base", L), ("size", L)] + [
        (name, U) for name in ("width", "height", "stride", "format", "rotation")
    ]


class Layout(c.Structure):
    _fields_ = [(key, L) for key in ("pitch", "required", "end")] + [("w", U), ("h", U)]


def expected(g, present, info_size):
    base, cap, w, h, stride, fmt, rot = g
    if present != 3 or info_size < 36:
        return 3, [0] * 6
    if fmt != 1:
        return 2, [0] * 6
    if (
        not base
        or base % 4
        or base + cap > TOP
        or not w
        or not h
        or stride < w
        or stride * 4 * h > cap
    ):
        return 3, [0] * 6
    return 1, [base, 1, stride * 4, w, h, 32]


def modes():
    # No panel assumptions. Include 90/270 rotation separately from stored width and height.
    good = (0x400000, 3200 * 2136 * 4, 3200, 2136, 3200, 1, 0)
    for p in range(4):
        for n in (0, 35, 36, 40, TOP):
            yield good, p, n
    for i, values in enumerate(
        (
            (0, 1, 8, TOP - 3),
            (0, good[1] - 1, TOP - good[0], TOP - good[0] + 1),
            (0, 1, (1 << 32) - 1),
            (0, 1, (1 << 32) - 1),
            (0, 3199, 3200, 3201),
            (0, 1, 2, 3, 4, 0xFFFFFFFF),
            (0, 90, 180, 270, 45),
        )
    ):
        for x in values:
            yield good[:i] + (x,) + good[i + 1 :], 3, 36
    yield (4, TOP - 4, 1, 1 << 31, 1 << 31, 1, 0), 3, 36
    rng = random.Random(0x074F80)
    for i in range(4096):
        w, h = rng.randint(1, 5120), rng.randint(1, 5120)
        stride = w + rng.randint(0, 256)
        cap = stride * h * 4
        base = rng.randint(1, 1000000) << 12
        fmt = 1
        kind = i % 8
        if kind == 0:
            fmt = rng.choice([0, 2, 3])
        if kind == 1:
            stride = w - 1
        if kind == 2:
            cap -= 1
        if kind == 3:
            base += 1
        if kind == 4:
            base = (TOP - cap + 4) & ~3
        yield (base, cap, w, h, stride, fmt, rng.choice((0, 90, 180, 270))), 3, 36


def replay(lib):
    lib.jh_uefi_video.argtypes = [P(Mode), U, L, P(L)]
    lib.jh_uefi_video.restype = c.c_int
    lib.jh_gop_validate.argtypes = [P(Mode), P(Layout)]
    lib.jh_gop_validate.restype = c.c_int
    stats = {1: 0, 2: 0, 3: 0}
    differential = 0
    observations = 0
    for fields, present, size in modes():
        arg = Mode(*fields)
        out = (L * 6)(*([TOP] * 6))
        ref, video = expected(fields, present, size)
        status = lib.jh_uefi_video(c.byref(arg), present, size, out)
        if ref != status or list(out) != video:
            raise ValueError("video divergence")
        stats[status] += 1
        layout = Layout()
        ok = lib.jh_gop_validate(c.byref(arg), c.byref(layout)) == 0
        # The board helper is rotation-aware and can also describe RGBX.
        if present == 3 and size >= 36 and arg.rotation in (0, 90, 180, 270):
            if (ok and arg.format == 1) != (status == 1):
                raise ValueError("board format or geometry")
            if ok and (
                layout.pitch != fields[4] * 4
                or layout.required != layout.pitch * fields[3]
                or layout.end != fields[0] + fields[1]
            ):
                raise ValueError("board sizes")
            differential += 1
            observations += int(ok and arg.format == 0 and status == 2)
    if min(stats.values()) <= 0 or not observations:
        raise ValueError("coverage")
    lib.mu_dynamic_oracle.argtypes = [P(B), c.c_size_t, P(L)]
    lib.mu_dynamic_oracle.restype = c.c_int
    p = mu.sim.policy()
    cases = mu.sim.cases()
    for item in cases:
        mu.oracle(lib, p, mu.sim.fixture(p, item))
    fn = lib.jh_darwin_tables
    fn.argtypes = [P(table.Desc), c.c_size_t, P(L), P(L), P(B), P(B)]
    fn.restype = c.c_int
    return dict(
        video_modes=sum(stats.values()),
        accepted=stats[1],
        unsupported=stats[2],
        invalid=stats[3],
        board_with_mode_info=differential,
        rgbx_only_board=observations,
        mu_trees=len(cases),
        window=table.run(fn),
        unexpected_differences=0,
    )
