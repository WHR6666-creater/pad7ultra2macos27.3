"""Cross-check each run, exclusion and padding slot against pinned loader headers."""

from pathlib import Path
import ctypes as c, json, random, subprocess

if __package__:
    from . import boot_session as bs, boot_session_demo as d, source_memory as sm
else:
    import boot_session as bs, boot_session_demo as d, source_memory as sm
t, w, m, r = bs.tables, bs.w, bs.m, bs.r
ROOT = sm.ROOT
U = c.c_uint64


class Desc(c.Structure):
    _fields_ = [
        ("type", c.c_uint32),
        ("pad", c.c_uint32),
        ("start", U),
        ("va", U),
        ("pages", U),
        ("attr", U),
    ]


def setup():
    key = "UniXNU/DarwinBoot"
    row = next(
        q for q in json.loads((ROOT / "repo-lock.json").read_text("utf8")) if q["slug"] == key
    )
    bs.check(row["resolved_sha"] == "e27fa7b0708023282b7bc9850e2b913efe96b51c", "E_ORACLE_PIN")
    for key in ("WindowSize.h", "MemoryWindow.h", "DarwinBoot.c"):
        sm.source(row, "DarwinBootPkg/Driver/" + key)
    subprocess.run(
        ["cmd.exe", "/d", "/c", r"tools\build_memory.cmd"], cwd=ROOT, timeout=80, check=True
    )
    fn = c.CDLL(str(ROOT / "build/memory/darwin.dll")).jh_darwin_tables
    fn.argtypes = [
        c.POINTER(Desc),
        c.c_size_t,
        c.POINTER(U),
        c.POINTER(U),
        c.POINTER(c.c_uint8),
        c.POINTER(c.c_uint8),
    ]
    fn.restype = c.c_int
    return fn, row["resolved_sha"]


def compare(fn, rows, base, size, head, offset, floor, fallback, ecap, ocap):
    desc = (Desc * len(rows))(
        *(Desc(typ, 0, a, 0, (b - a) // 4096, attr) for a, b, typ, attr, _ in rows)
    )
    limits = (U * 8)(base, size, head, offset, floor, fallback, ecap, ocap)
    out = (U * 8)()
    e, x = [(c.c_uint8 * 1024)(*([0xCC] * 1024)) for _ in range(2)]
    bs.check(fn(desc, len(rows), limits, out, e, x) == 1, "E_TABLE_ORACLE")
    ex = t.exclusions(rows, base, size, ecap)
    ext = t.outside(rows, base, size, ocap)
    runs = t.eligible(rows, (1, 2, 7))
    usable = m.total(m.intersect(runs, [(base, base + size)]))
    try:
        rank = bs.candidate(rows, offset, size, head, floor)
    except ValueError as exc:
        if str(exc) != "E_CONTIGUOUS":
            raise
        rank = 0
    bs.check(
        list(out)
        == [
            w.auto_size(runs, fallback),
            rank,
            len(ex),
            m.total(ex),
            len(ext),
            m.total(ext),
            usable,
            max(size // 64, w.BLOCK),
        ],
        "E_TABLE_DIFFERENCE",
    )
    for buf, values, n in ((e, ex, ecap), (x, ext, ocap)):
        bs.check(bytes(buf) == d.pairs(values, n) + b"\xcc" * (16 * (64 - n)), "E_TABLE_WIRE")
    return m.total(ex) + usable - size


def run(fn):
    actual = 0
    for name, params in d.variants():
        bundle = d.bundle(**params)
        prepared = bs.derive(*bundle, kind="synthetic")
        checked = bs.compare(prepared)
        files = bundle[4]
        meta = r.parse_json(bundle[1]["snapshot.json"])["efi"]
        _, view, o, _ = prepared["inputs"]
        config, floor, holes, ext = bs.bv.parse_projection(view)
        for data in (files[bs.NAMES[3]], files[bs.NAMES[2]], bundle[1]["efi.bin"]):
            compare(
                fn,
                bs.efi(data, meta),
                o["kernel_pa"],
                checked["window"],
                checked["head"],
                o["kernel_va"] % w.BLOCK,
                floor,
                config,
                len(holes) // 16,
                len(ext) // 16,
            )
            actual += 1
    rng = random.Random(0xD205366)
    compressed = 0
    capped = 0
    n = 2000
    for i in range(n):
        rows = []
        for start in (16 * w.M, 4 * w.G):
            a = start
            for _ in range(rng.randint(8, 52)):
                z = rng.choice((1, 2, 3, 4, 8, 16, 32, 48, 128))
                b = a + z * w.M
                typ = rng.choice((0, 1, 2, 3, 4, 5, 7, 7, 7))
                rows.append((a, b, typ, 8, "synthetic"))
                a = b + rng.choice((0, 0, 0, 4096, 4 * w.M))
        rng.shuffle(rows)
        base = 4 * w.G + 32 * w.M
        size = rng.choice((256, 512, 1024, 2048)) * w.M
        cap, other = rng.choice((1, 2, 3, 4, 8, 16, 64)), rng.choice((1, 2, 4, 8, 64))
        if compare(fn, rows, base, size, 32 * w.M, (i % 4) * w.M, 4 * w.G, 256 * w.M, cap, other):
            compressed += 1
        if len(t.outside(rows, base, size, 64)) > other:
            capped += 1
    bs.check(compressed and capped, "E_TABLE_COVERAGE")
    return dict(
        session_maps=actual,
        random_maps=n,
        compressed_exclusions=compressed,
        capped_outside=capped,
        mismatches=0,
    )


def main():
    r.publish(bs.OUT, "oracle", bs.blocked(ValueError("E_INCOMPLETE")), "# 上游对照未通过\n")
    fn, sha = setup()
    result = run(fn)
    print(result)
    r.publish(
        bs.OUT,
        "oracle",
        dict(**bs.FAIL, **result, status="host-verified", pinned_source=sha, scope="synthetic"),
        "# 以锁定的 DarwinBoot 源码复核内存表\n\n"
        f"用未改的 MemoryWindow.h 复算 {result['session_maps']} 张分阶段合成图和 {result['random_maps']} 组随机图，"
        f"其中 {result['compressed_exclusions']} 组需要合并排除段，{result['capped_outside']} 组外部段超过槽位。"
        "逐字节比较两张表、末端填充、写入边界和起点排名。零差异。没有执行固件。\n\n"
        f"[原始头文件](https://github.com/UniXNU/DarwinBoot/blob/{sha}/DarwinBootPkg/Driver/MemoryWindow.h)\n",
    )


if __name__ == "__main__":
    main()
