"""Exercise two independent x64 builds against a reference decoder. Synthetic bytes only."""

from collections import Counter
import ctypes as ct
import struct

if __package__:
    from . import boot_session as bs, boot_session_demo as d, host_board as host
else:
    import boot_session as bs, boot_session_demo as d, host_board as host
bv = bs.bv
u8, u32, u64, sz = ct.c_uint8, ct.c_uint32, ct.c_uint64, ct.c_size_t
ptr = ct.POINTER
keys = (
    "window",
    "excluded",
    "actual",
    "outside",
    "head",
    "tree_pa",
    "video_bytes",
    "whole_page_bytes",
)


class Span(ct.Structure):
    _fields_ = [("start", u64), ("end", u64)]


class Gop(ct.Structure):
    _fields_ = [
        (k, u64 if i < 2 else u32)
        for i, k in enumerate(
            ("base", "size", "width", "height", "pixels_per_line", "format", "rotation")
        )
    ]


class Obs(ct.Structure):
    _fields_ = [(k, u64 if i < 11 else u32) for i, k in enumerate(bv.OBS_FIELDS)] + [("gop", Gop)]


class Result(ct.Structure):
    _fields_ = [(k, u64) for k in keys]


def bind(lib):
    fn = lib.jh_boot_review
    fn.argtypes = [ptr(u8), sz, ptr(u8), sz, ptr(Obs), ptr(Span), sz, ptr(Result)]
    fn.restype = ct.c_int
    return fn


def check_abi():
    bs.check(
        [ct.sizeof(s) for s in (Span, Gop, Obs, Result)] == [16, 40, 152, 64]
        and Obs.gop.offset == 112,
        "E_C_ABI",
    )


def run_functions(fns, inputs, counts, reason):
    a, t, obs, spans = inputs
    try:
        expected = bv.review(a, t, obs, spans)[0]
    except (ValueError, OverflowError, KeyError, struct.error):
        expected = None
    data = (u8 * len(a)).from_buffer_copy(a)
    view = (u8 * len(t)).from_buffer_copy(t)
    o = Obs(*(obs[k] for k in bv.OBS_FIELDS), Gop(**obs["gop"]))
    v = (Span * len(spans))(*(Span(*s) for s in spans))
    statuses = []
    for fn in fns:
        result = Result(*([0xFEED] * len(keys)))
        code = fn(data, len(a), view, len(t), ct.byref(o), v, len(v), ct.byref(result))
        statuses.append(code)
        values = {k: getattr(result, k) for k in keys}
        if (expected is None and (not code or any(values.values()))) or (
            expected is not None and (code or expected != values)
        ):
            raise ValueError(f"native mismatch {reason} {code} py_ok={expected is not None}")
    bs.check(len(set(statuses)) == 1, "E_COMPILER_DISAGREEMENT")
    counts["accepted" if not code else "rejected"] += 1
    return code


def changed(buf, i, bit):
    return buf[:i] + bytes((buf[i] ^ (1 << bit),)) + buf[i + 1 :]


def exercise(libraries):
    check_abi()
    fns = [bind(lib) for lib in libraries]
    counts = Counter()
    cases = {}
    for key, params in d.variants():
        data = bs.derive(*d.bundle(**params), kind="synthetic")
        a, v, o, s = data["inputs"]
        ref = bs.compare(data)
        bs.check(run_functions(fns, (a, v, o, s), counts, key) == 0, "E_GOLDEN")
        # A change to a non-authoritative field can be structurally valid.
        # The separate outer layer always checks the original detached digest.
        for i in range(len(a)):
            for bit in range(8):
                run_functions(fns, (changed(a, i, bit), v, o, s), counts, f"{key} args {i} {bit}")
        for i in range(len(v)):
            for bit in range(8):
                run_functions(fns, (a, changed(v, i, bit), o, s), counts, f"{key} view {i} {bit}")
        for name, typ in Obs._fields_[:-1]:
            for n in (0, 1, 2, 3, 4096, 16384, typ(-1).value):
                run_functions(fns, (a, v, dict(o, **{name: n}), s), counts, key + " obs " + name)
        for name, typ in Gop._fields_:
            for n in (0, 1, 90, 2136, 3200, typ(-1).value):
                run_functions(
                    fns,
                    (a, v, dict(o, gop=dict(o["gop"], **{name: n})), s),
                    counts,
                    key + " gop " + name,
                )
        for cut in range(len(v)):
            run_functions(fns, (a, v[:cut], o, s), counts, key + " truncated")
        for bad in ([], s[1:], s[:-1], s[::-1], s + s, [(0, 1)], [(32 * d.G, 33 * d.G)], s * 1025):
            run_functions(fns, (a, v, o, bad), counts, key + " ranges")
        for bad in (a[:10], a[:-1], a + b"\0", b""):
            run_functions(fns, (bad, v, o, s), counts, key + " args")
        cases[key] = {
            "arg_bit_changes": 8 * len(a),
            "adt_bit_changes": 8 * len(v),
            "short_views": len(v),
            "actual_bytes": ref["actual"],
        }
    for fn in fns:
        res = Result(*([1] * len(keys)))
        bs.check(
            fn(None, 0, None, 0, None, None, 0, ct.byref(res)) != 0
            and not any(bytes(res))
            and fn(None, 0, None, 0, None, None, 0, None) != 0,
            "E_NULL",
        )
    bs.check(counts["rejected"] > 90000, "E_TEST_SHORT")
    return dict(
        **bs.FAIL,
        status="host-verified",
        source="synthetic",
        cases=cases,
        counts_per_compiler=dict(counts),
        compilers=list(host.VENDORS),
        disagreements=0,
        executed_target_code=False,
    )


def main():
    bs.r.publish(bs.OUT, "native", bs.blocked(ValueError("E_INCOMPLETE")), "# 交接对照尚未通过\n")
    host.verify_artifacts()
    report = exercise(host.libraries())
    c = report["counts_per_compiler"]
    bs.r.publish(
        bs.OUT,
        "native",
        report,
        "# 启动交接差分验证\n\n"
        f"在两套独立编译的主机驱动库上各运行 {sum(c.values()):,} 项比较，分别接受 {c['accepted']:,} 项、"
        f"拒绝 {c['rejected']:,} 项，两套 C 与 Python 无分歧。拒绝时输出须清零。\n\n"
        "比较包括所有合成参数及投影的逐位反转、截断、无效范围、空指针和边界值。"
        "部分结构仍可合法解析，外层摘要绑定单独验证。没有执行 ARM 代码。\n\n[明细](native.json)\n",
    )
    print(c, "per compiler", host.VENDORS)


if __name__ == "__main__":
    main()
