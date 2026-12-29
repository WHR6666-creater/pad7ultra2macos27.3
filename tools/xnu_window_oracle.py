"""Cross-check only reviewed pure range math from the candidate, with no hardware imports."""

import ctypes as c, random, subprocess

if __package__:
    from . import boot_session as bs, boot_session_demo as demo, rehearsal_sources as rs
else:
    import boot_session as bs, boot_session_demo as demo, rehearsal_sources as rs

r, m, bv, xo, w, need = bs.r, bs.m, bs.bv, bs.xo, bs.w, bs.check
HOME = rs.ROOT / "build/xnu-window"
TOP = "profiles/os/macos-27.3-26C62/patches/xnu-12377/"
SECTIONS = {
    "window-memory-excluded-ranges.patch": (
        "a53fdc0d23cdac9d8764e81e64a37cbfa8cb46967ea1151ca7eedd20467fb9e0",
        203,
        311,
        "f9ec7be3318894fb8e0802e67752adcec0b5e53193da20bc788dd62d9a857f84",
    ),
    "window-outside-memory-adoption.patch": (
        "9496b5b0f92c93e55a00f878a8619e8f5ec9839dc82be71408bc3e408cf36f53",
        328,
        434,
        "455b650c357ca4ca8affc9098ada7e01f4e169012a2d90c322462cd63841eb27",
    ),
}
U = c.c_uint64
B = c.c_uint8
P = c.POINTER


def prepare():
    row = rs.base(rs.FORK)
    folder = rs.snapshot(row)
    license = (folder / "LICENSE").read_bytes()
    need(
        r.digest(license)
        == row["files"]["LICENSE"]
        == "5b1d3d911103cb0f41641ec0964c5ac1f7e229f57aa072b6ac38bae913a1307b",
        "E_LICENSE",
    )
    HOME.mkdir(parents=True, exist_ok=True)
    locked = r.parse_json(r.read_bytes(rs.OUT / "myendless1--UniXNU.json"))
    need(locked["resolved_sha"] == row["resolved_sha"], "E_REVISION")
    pieces = []
    for name, (sha, first, last, allowed) in SECTIONS.items():
        data = (folder / (TOP + name)).read_bytes()
        need(r.digest(data) == sha == locked["files"][TOP + name], "E_COMMIT")
        lines = data.decode("utf8").splitlines()[first:last]
        need(all(s.startswith("+") for s in lines), "E_WINDOW_FILE")
        body = ("\n".join(s[1:] for s in lines) + "\n").encode()
        need(r.digest(body) == allowed, "E_WINDOW_FUNCTIONS")
        pieces.append(body)
    # This temporary translation unit only runs the seven allow-listed range
    # routines in x86-64 Windows. The license travels with that private copy.
    inc = b"/*\n" + license + b"\n*/\n" + b"\n".join(pieces)
    (HOME / "window-functions.inc").write_bytes(inc)
    (HOME / "LICENSE").write_bytes(license)
    subprocess.run(
        ["cmd.exe", "/d", "/c", r"tools\xnu_window_build.cmd"], cwd=rs.ROOT, check=True, timeout=50
    )
    func = c.CDLL(str(HOME / "windows-only.dll")).jh_window_oracle
    func.argtypes = [P(U), P(B), c.c_uint, P(B), c.c_uint, P(B), c.c_uint, P(U), P(U), P(U)]
    func.restype = c.c_int
    return func


def check(func, page, base, size, top, holes, external, kept, dram, enabled, expect_reject=False):
    need(max(len(holes), len(external), len(kept)) <= 64, "E_TOO_MANY")

    def arr(items):
        return (B * 1024).from_buffer_copy(demo.pairs(items, 64))

    params = (U * 7)(page, base, size, top, dram[0], dram[1] - dram[0], int(enabled))
    summary = (U * 6)()
    a, b = (U * 128)(), (U * 128)()
    code = func(
        params,
        arr(holes),
        len(holes),
        arr(external),
        len(external),
        arr(kept),
        len(kept),
        summary,
        a,
        b,
    )
    if expect_reject:
        need(code == 1, "E_PANIC_MISSING")
        return None
    need(code == 0, "E_C_ORACLE")
    model, runs = xo.model(page, base, dram, enabled, external, kept)
    # Independently round by taking the complement of all complete pages.
    span = [(base, base + size)]
    whole = m.align(m.subtract(span, holes), page)
    excluded = m.subtract(span, whole)

    def pairs(buf, n):
        return list(zip(buf[: n * 2 : 2], buf[1 : n * 2 : 2]))

    need(pairs(a, summary[0]) == excluded and summary[1] == m.total(excluded), "E_EXCLUDED")
    need(pairs(b, summary[2]) == runs, "E_RUNS")
    need(
        summary[4] - summary[3] == model["aperture_bytes"]
        and summary[5] == w.round_up(16 * len(excluded), page),
        "E_APERTURE",
    )
    return model, m.total(whole)


def cases(func):
    total = 0
    for name, params in demo.variants():
        prep = bs.derive(*demo.bundle(**params), kind="synthetic")
        checked = bs.compare(prep)
        args, view, obs, allowed = prep["inputs"]
        raw = bv.parse_projection(view)
        _, _, external = bv.review(args, view, obs, allowed)
        a = obs["kernel_pa"]
        holes = bv.rows(raw[2], a, a + checked["window"], 4096)
        dram, kept = xo.parse(prep["outside"])
        model, inside = check(
            func,
            obs["page_size"],
            a,
            checked["window"],
            obs["top_pa"],
            holes,
            external,
            kept,
            dram,
            prep["outside"]["enabled"],
        )
        need(
            inside == checked["whole_page_bytes"]
            and model["eligible_bytes"] == checked["outside_eligible"],
            "E_PAGE_ACCOUNTING",
        )
        total += 1
    rng = random.Random(0x260062)
    n = 1000
    rounded = retained = 0
    for page in (4096, 16384):
        base, size, top = 4 * w.G, 2 * w.G, 4 * w.G + 16 * w.M
        check(func, page, base, size, top, [(top, top + 4096)], [], [], (0, 12 * w.G), True, True)
        for i in range(n):
            intervals = []
            for k in range(rng.randint(1, 18)):
                a = base + rng.randrange(256, 2040) * w.M + rng.randrange(4) * 4096
                intervals.append((a, a + rng.randint(1, 150) * 4096))
            external = [
                (w.M * (16 + j * 48), w.M * (32 + j * 48)) for j in range(rng.randint(1, 12))
            ]
            external.extend([(base + size, base + size + 64 * w.M), (32 * w.G, 33 * w.G)])
            kept = []
            for j in range(rng.randrange(0, 9)):
                start = w.M * (17 + j * 48) + rng.randint(0, 900)
                kept.append((start, start + rng.randint(1, 64) * 4096))
            low = rng.choice([0, 0, 32 * w.M, w.G])
            model, inside = check(
                func, page, base, size, top, intervals, external, kept, (low, 12 * w.G), bool(i % 5)
            )
            if inside < size - m.total(intervals):
                rounded += 1
            if model["held_or_disabled_bytes"] and kept and i % 5:
                retained += 1
    need(rounded and retained, "E_SHORT_EXERCISE")
    return dict(
        sessions=total,
        random=2 * n,
        extra_page_loss=rounded,
        kept_reduced=retained,
        head_rejections=2,
        disagreements=0,
    )


def main():
    r.publish(
        bs.OUT, "xnu-ranges", bs.blocked(ValueError("E_INCOMPLETE")), "# XNU 页区间对照未完成\n"
    )
    result = cases(prepare())
    record = dict(
        **bs.FAIL,
        status="host-verified",
        scope="synthetic-math-only",
        extracted_hashes=SECTIONS,
        results=result,
        target_objects_executed=False,
    )
    r.publish(
        bs.OUT,
        "xnu-ranges",
        record,
        "# 由 26C62 候选补丁复核整页区间\n\n"
        f"采用锁定的 7 个区间函数，核对 {result['sessions']} 组脱敏结构的合成样例、"
        f"{result['random']} 组随机布局和两组首段冲突，零分歧。"
        "主机适配器只返回进程内的固定数组，不执行固件、物理读写、页表映射或页面接管过程。"
        "拒绝与实际管理页数仍须同轮独立记录。\n\n[逐项摘要](xnu-ranges.json) · [适配器](../../tests/native/xnu_window_view.c)\n",
    )
    print(result)


if __name__ == "__main__":
    main()
