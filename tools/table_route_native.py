"""Use the same synthetic buffers on both independent Windows host builds."""

import ctypes as c

if __package__:
    from . import table_route as t, hob_review_native as n
else:
    import table_route as t, hob_review_native as n
U, Q, B, P = n.U, n.Q, n.B, n.P
need = t.need


class Stage(c.Structure):
    _fields_ = [(k, Q if i < 2 else P(B) if i < 4 else U) for i, k in enumerate(t.STAGE)]


def native(lib):
    fn = lib.jh_table_review
    fn.argtypes = [P(n.Evidence), P(B), U, P(B), U, P(B), U, P(n.Span), U, P(Stage), U, P(n.Result)]
    fn.restype = c.c_int
    return fn


def exercise(fn, case, views, valid):
    e = n.Evidence(**case["evidence"])
    block = [(B * len(case[k])).from_buffer_copy(case[k]) for k in ("origin", "copy", "live")]
    cuts = (n.Span * len(case["denied"]))(*(n.Span(*r) for r in case["denied"]))
    array = (Stage * len(views))()
    allbuf = [*block, cuts, e, array]
    for obs, row in zip(views, array):
        for k, x in obs.items():
            if k in ("tables", "descriptors"):
                x = (B * len(x)).from_buffer_copy(x)
                allbuf.append(x)
            setattr(row, k, x)
    before = [bytes(x) for x in allbuf]
    out = n.Result(*([0xA5] * 6))
    args = [v for b in block for v in (b, len(b))]
    result = fn(e, *args, cuts, len(cuts), array, len(views), c.byref(out))
    need(before == [bytes(x) for x in allbuf], "E_MODIFIED_INPUT")
    try:
        expected = t.validate(case, views)
    except ValueError:
        expected = None
    need(valid == (expected is not None), "E_REFERENCE")
    if valid:
        need(
            result == 0 and expected == {k: getattr(out, k) for k, _ in n.Result._fields_},
            "E_C_RESULT",
        )
    else:
        need(result != 0 and bytes(out) == bytes(c.sizeof(out)), "E_C_DID_NOT_CLEAR")
    return result


def run(lib):
    fn = native(lib)
    ok = bad = 0
    for case, maps in t.positives():
        exercise(fn, case, maps, True)
        ok += 1
    for case, maps in t.negatives():
        exercise(fn, case, maps, False)
        bad += 1
    case, maps = t.example(typ=4)
    need(exercise(fn, case, maps, False) == 13, "E_TYPE4")
    out = n.Result(*([3] * 6))
    need(
        fn(None, None, 0, None, 0, None, 0, None, 0, None, 3, c.byref(out)) != 0
        and not any(bytes(out)),
        "E_NULL_INPUT",
    )
    need(fn(None, None, 0, None, 0, None, 0, None, 0, None, 0, None) != 0, "E_NULL_OUTPUT")
    return dict(
        accepted=ok,
        rejected=bad,
        current_provider_rejected=1,
        null_controls=2,
        calls=ok + bad + 3,
        unexpected_differences=0,
    )


def main():
    if __package__:
        from . import uefi_objects as firmware, host_board as host
    else:
        import uefi_objects as firmware, host_board as host
    rec = t.h.rec
    rec.publish(t.OUT, "native", dict(**t.SAFE, status="incomplete"), "# 主机实编核对尚未完成\n")
    host.verify_artifacts()
    u = firmware.verify_local()
    # Derive the bytes from the actual MdePkg C declaration, not the Python string.
    probe = c.CDLL(str(firmware.BUILD / "X64/compare.dll")).jh_uefi_table_probe
    probe.argtypes = [P(B)]
    probe.restype = c.c_int
    out = (B * 16)()
    need(probe(out) == 1 and bytes(out) == t.GUID and probe(None) == 0, "E_FDT_GUID")
    t.h.sources()
    base = "Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.c"
    src = (t.ROOT / "refs/ayyy7128/Mu-XringO1" / t.h.mu.MU / base).read_text("utf8")
    a = src.index("AllocatePages (AllocateAnyPages, EfiBootServicesData")
    b = src.index("CopyMem ((VOID *)(UINTN)CopyAddr")
    d = src.index("InstallConfigurationTable (&gFdtTableGuid")
    need(a < b < d and "EfiACPIReclaimMemory" not in src, "E_PROVIDER_CHANGED")
    one, two = [run(lib) for lib in host.libraries()]
    need(one == two, "E_NATIVE_DIFF")
    doc = dict(
        **t.SAFE,
        status="host-verified",
        tested_on="Windows x64 synthetic only",
        header_guid_verified=True,
        provider_type="EfiBootServicesData",
        standard_type="EfiACPIReclaimMemory",
        header_side_sha256=u["host_dll_sha256"],
        coff_sha256=u["objects"]["JinghuHob"]["sha256"],
        object_source_sha256=u["input_sha256"]["drivers/handoff/JinghuHob.c"],
        per_build=one,
    )
    rec.publish(
        t.OUT,
        "native",
        doc,
        "# O80 设备树配置表主机对照\n\n"
        "微软 Mu 头文件中的设备树标识与 64 位表项在本地对照成立。"
        f'Windows MSVC、Clang 各调用 {one["calls"]} 次，差异为零。'
        "对照当前 O80 源码类型的额外反例按预期拒绝。"
        "不认定存在实机配置表、HOB 或已发布的启动介质。"
        "参见[交接条件](../../docs/table-route.md)及[编译记录](../uefi-units/summary.md)。\n",
    )
    print(one)


if __name__ == "__main__":
    main()
