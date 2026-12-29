"""Local A/B comparison of FDT copy lifetime. Only pre-parsed synthetic trees are admitted.

The published provider and table consumer are never changed. We create two
independent sequences; a user-supplied capture cannot be converted here.
"""

import argparse
import ctypes as c
import re
from copy import deepcopy
from itertools import product

if __package__:
    from . import table_route as t, table_route_native as native, boot_table_oracle as oracle
else:
    import table_route as t, table_route_native as native, boot_table_oracle as oracle

h, need, m = t.h, t.need, t.m
U, Q, B, P = native.U, native.Q, native.B, native.P
SAFE = dict(
    **t.SAFE,
    executed_target_code=False,
    upstream_modified=False,
    services_called=0,
    captures_read=0,
    capture_rules_changed=False,
    table_registered=False,
)
OUT = t.OUT
TYPES = ("EfiBootServicesData", "EfiACPIReclaimMemory")
SIZES = (1, 2, 5)
STEPS = (40, 48, 64, 4096)
LENGTHS = (511, 512, 513)
MIB = 1 << 20


def provider_type(src):
    found = re.findall(
        r"\bgBS->AllocatePages\s*\(\s*AllocateAnyPages\s*,\s*(\w+)\s*,\s*"
        r"EFI_SIZE_TO_PAGES\s*\(\s*FdtSize\s*\)\s*,\s*&CopyAddr\s*\)\s*;",
        src,
    )
    need(found == [TYPES[0]] and src.count("gBS->AllocatePages") == 1, "E_PROVIDER_TYPE")
    return found[0]


def checked_size(tree):
    h.cells(tree)
    need(int.from_bytes(tree[4:8], "big") == len(tree), "E_TOTAL")
    return -(-len(tree) // h.PAGE) * h.PAGE


def prepare(fn, tree, mode):
    cap = checked_size(tree)
    need(type(mode) is int and mode in (0, 1), "E_MODE")
    kind = (4, 9)[mode]
    if fn is None:
        return kind, memoryview(tree).tobytes()
    src = (B * len(tree)).from_buffer_copy(tree)
    buf = (B * (cap + 32))()
    c.memset(buf, 0xA5, len(buf))
    sentry = bytes(buf[:16])
    dst = c.cast(c.byref(buf, 16), P(B))
    chosen = fn(src, len(tree), dst, cap, mode)
    need(chosen == kind and bytes(src) == tree, "E_SOURCE")
    observed = bytes(buf)
    need(observed == sentry + tree + bytes(cap - len(tree)) + sentry, "E_OUTPUT")
    return chosen, observed[16 : 16 + len(tree)]


def maps_for(kind, length, width, pages, step):
    need(type(kind) is int and kind in (4, 9), "E_TYPE")
    need(
        all(type(v) is int for v in (length, width, pages, step))
        and length in LENGTHS
        and width in (1, 2)
        and pages in SIZES
        and step in STEPS,
        "E_VECTOR",
    )
    case, views = t.example(length, width, step=step, pages=pages, typ=kind)
    # Put eligible pages against BOTH edges. Without the copy these would
    # coalesce in the outside table, making false promotion observable.
    lo = case["evidence"]["copy_start"]
    for view in views:
        middle = view["descriptors"][step:-step]
        t.replace_map(
            view,
            t.desc(7, lo - 2 * MIB, 512, step=step)
            + middle
            + t.desc(7, lo + pages * h.PAGE, 512, step=step),
        )
    return case, views


def window_check(case, views, fn):
    """Check both the exclusion and lower-window path against real loader table code."""
    e = case["evidence"]
    lo = e["copy_start"]
    held = [(lo, lo + e["copy_size"])]
    checked = []
    for v in views:
        rows = oracle.bs.efi(
            v["descriptors"],
            dict(descriptor_size=v["stride"], descriptor_version=1, byteorder="little"),
        )
        need(not m.subtract(held, oracle.t.eligible(rows, (4, 9))), "E_RESERVATION")
        need(not m.intersect(held, oracle.t.eligible(rows, (1, 2, 7))), "E_PROMOTION")
        for base in (0, 4 << 30):
            size = 256 * MIB
            exclusions = oracle.t.exclusions(rows, base, size, 64)
            external = oracle.t.outside(rows, base, size, 64)
            need(not m.intersect(external, held), "E_EXT")
            if base == 0:
                need(held[0] in exclusions, "E_EXCLUSION")
            else:
                need(
                    len(external) == 2 and external[0][1] == lo and external[1][0] == lo + 65536,
                    "E_OUTSIDE_GAP",
                )
            if fn is not None:
                oracle.compare(fn, rows, base, size, 128 * MIB, 0, 4 << 30, size, 64, 64)
            checked.append((exclusions, external, oracle.t.eligible(rows, (1, 2, 7))))
    return checked


def expect_invalid(call, msg):
    try:
        call()
    except ValueError as exc:
        need(str(exc) == msg, "E_UNEXPECTED_" + str(exc))
    else:
        raise ValueError("E_ACCEPTED_" + msg)


def matrix(copy_fn=None, window_fn=None, consumers=()):
    pairs = refusals = 0
    for length, width, pages, step in product(LENGTHS, (1, 2), SIZES, STEPS):
        args = (length, width, pages, step)
        seed = t.example(length, width, step=step, pages=pages)[0]["origin"]
        previous = None
        for mode in (0, 1):
            kind, copied = prepare(copy_fn, seed, mode)
            case, views = maps_for(kind, *args)
            need(
                case["origin"] == seed and checked_size(seed) == case["evidence"]["copy_size"],
                "E_FIXTURE_BIND",
            )
            case["copy"] = copied
            observed = window_check(case, views, window_fn)
            if mode == 0:
                previous = observed
                expect_invalid(lambda: t.validate(case, views), "E_DTB_LIFETIME")
            else:
                need(previous == observed, "E_RAM_CHANGE")
                t.validate(case, views)
            expect_invalid(lambda: h.review(case), "E_HOB_ENTRY")
            for table_fn, hob_fn in consumers:
                need(
                    native.exercise(table_fn, case, views, mode == 1) == (0 if mode else 13),
                    "E_C_TABLE",
                )
                native.n.exercise(hob_fn, case, False)
            if mode == 1:
                for i in range(3):
                    for bad in (4, 7):
                        drift = deepcopy(views)
                        raw = bytearray(drift[i]["descriptors"])
                        raw[step] = bad  # corrupt one copy descriptor at exactly one stage
                        drift[i]["descriptors"] = bytes(raw)
                        expect_invalid(lambda: t.validate(case, drift), "E_DTB_LIFETIME")
                        for table_fn, _ in consumers:
                            need(native.exercise(table_fn, case, drift, False) == 13, "E_C_DRIFT")
                        refusals += 1
        pairs += 1
    return dict(
        pairs=pairs,
        provider_rejected=pairs,
        proposed_table_accepted=pairs,
        original_hob_rejected=2 * pairs,
        single_stage_rejected=refusals,
        window_comparisons=2 * 3 * 2 * pairs,
        promotions_to_ram=0,
        differences=0,
    )


def padded_tree(n):
    """The test FDT has unused space after the strings block, included in totalsize."""
    tree = h.minimal()["origin"]
    need(type(n) is int and len(tree) <= n <= h.LIMIT + 1, "E_PAD")
    return tree[:4] + n.to_bytes(4, "big") + tree[8:] + bytes(n - len(tree))


def boundaries(fn):
    for n in (4095, 4096, 4097, h.LIMIT - 1, h.LIMIT):
        for mode in (0, 1):
            prepare(fn, padded_tree(n), mode)
    over = padded_tree(h.LIMIT + 1)
    src = (B * len(over)).from_buffer_copy(over)
    dst = (B * (h.LIMIT + h.PAGE))()
    c.memset(dst, 0x99, len(dst))
    before = bytes(dst)
    need(
        fn(src, len(src), dst, len(dst), 1) == 0 and bytes(dst) == before and bytes(src) == over,
        "E_CAP",
    )
    return dict(valid=10, rejected=1)


def bad_buffers(fn):
    """These deliberately invalid calls have bounded, owned storage on both sides."""
    tree = t.example()[0]["origin"]
    n, cap = len(tree), h.PAGE
    a = (B * n).from_buffer_copy(tree)
    b = (B * (cap * 2))()
    c.memset(b, 0xBC, len(b))
    saved = bytes(b)
    alt = (B * n).from_buffer_copy(tree)
    wrong = (B * n).from_buffer_copy(tree)
    alt[3] ^= 1
    wrong[7] ^= 1
    controls = [
        (None, n, b, cap, 1),
        (a, n, None, cap, 1),
        (a, n, b, cap, 2),
        (a, n, b, cap, 0xFFFFFFFF),
        (a, n, b, cap - 1, 1),
        (a, n, b, 2 * cap, 0),
        (a, n - 1, b, cap, 1),
        (a, 39, b, cap, 0),
        (alt, n, b, cap, 1),
        (wrong, n, b, cap, 1),
    ]
    for args in controls:
        orig = [bytes(o) for o in (a, alt, wrong)]
        need(
            fn(*args) == 0 and bytes(b) == saved and orig == [bytes(o) for o in (a, alt, wrong)],
            "E_MUTATION",
        )
    for origin, dest in ((0, 0), (0, n - 1), (cap - 1, 0)):
        c.memmove(c.byref(b, origin), tree, n)
        before = bytes(b)
        ptr = lambda pos: c.cast(c.byref(b, pos), P(B))
        need(fn(ptr(origin), n, ptr(dest), cap, 1) == 0 and bytes(b) == before, "E_ALIAS")
    return len(controls) + 3


def native_run():
    if __package__:
        from . import uefi_objects as u, host_board as host
    else:
        import uefi_objects as u, host_board as host
    upstream = h.sources()["files"][h.inp.DXE]
    src = t.ROOT / "refs" / upstream["slug"] / upstream["revision"] / h.inp.DXE
    kind = provider_type(src.read_text("utf8"))
    abi = u.verify_local()
    host.verify_artifacts()
    lib = c.CDLL(str(u.BUILD / "X64/compare.dll"))
    fn = lib.jh_uefi_fdt_policy
    fn.argtypes = [P(B), U, P(B), U, U]
    fn.restype = U
    loader = lib.jh_darwin_tables
    loader.argtypes = [P(oracle.Desc), c.c_size_t, P(Q), P(Q), P(B), P(B)]
    loader.restype = c.c_int
    consumers = [(native.native(dll), native.n.bind(dll)) for dll in host.libraries()]
    need(len(consumers) == 2, "E_CONSUMERS")
    count = matrix(fn, loader, consumers)
    return dict(
        **SAFE,
        status="host-verified",
        counts=count,
        checked_consumers=len(consumers),
        provider=kind,
        proposal=TYPES[1],
        invalid_buffers=bad_buffers(fn),
        size_controls=boundaries(fn),
        provider_sha256=upstream["sha256"],
        provider_revision=upstream["revision"],
        object_sha256=abi["objects"]["fdt_policy"]["sha256"],
        source_sha256=abi["input_sha256"]["tests/native/uefi_fdt_policy.c"],
        host_sha256=abi["host_dll_sha256"],
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--native", action="store_true")
    real = ap.parse_args().native
    name = "policy-native" if real else "policy"
    h.rec.publish(OUT, name, dict(**SAFE, status="incomplete"), "# 设备树保留类型尚未核对\n")
    out = native_run() if real else dict(**SAFE, status="synthetic-only", counts=matrix())
    row = out["counts"]
    extra = (
        f'本轮使用 Mu 的 X64 头文件编译本地副本实现，拒绝 {out["invalid_buffers"]} 个无效或别名输入。另对两种策略各测 5 个整页与 2 MiB 边界，超限 1 字节也拒绝。'
        "再用两套板级 C 库逐项核对结果，用 DarwinBoot 头文件复核排除表与窗外页。"
        if real
        else "本轮仅使用 Python 参考实现。"
    )
    h.rec.publish(
        OUT,
        name,
        out,
        "# 设备树副本的保留类型对照\n\n"
        f'在 {row["pairs"]} 对独立合成样例中，类型 4 全部拒绝，类型 9 全部通过本地标准表路径。'
        f'安装、查找或最终交接只要有一处变为 4 或普通内存，{row["single_stage_rejected"]} 组均拒绝。'
        f'原入口仍缺少 HOB，两类样例共拒绝 {row["original_hob_rejected"]} 组。'
        f'对照 {row["window_comparisons"]} 组窗口，未将副本页计入 RAM。\n\n'
        + extra
        + "未修改现有记录、上游源码、固件或设备。没有建立可启动入口。"
        "详见[实现范围](../../docs/table-route.md)。\n",
    )
    print(name, row)


if __name__ == "__main__":
    main()
