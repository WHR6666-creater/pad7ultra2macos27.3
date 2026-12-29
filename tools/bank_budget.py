"""O80 memory sensitivity. No change to the permission map, no device reads or probe output."""

import argparse, json, tomllib

if __package__:
    from . import mu_dynamic as sim, boot_tables as tables, os_records as rec
else:
    import mu_dynamic as sim, boot_tables as tables, os_records as rec
m, w, ROOT = sim.m, sim.window, sim.ROOT
M, G, D = 1 << 20, 1 << 30, 10**9
OUT = ROOT / "reports/memory/budget"
STATIC = "276dfa796c8addf3cc6fc5cbfd360f87bad34ff221313e28ca4a76e60f4f9a93"
SLOTS = (1, 2, 3, 4, 8, 12, 13, 16, 32, 64)
BLOCKED = dict(
    device_verified=False,
    authorized_increment_bytes=0,
    bank2_counted_bytes=0,
    handoff_candidate_bytes=None,
    xnu_owned_bytes=None,
    runtime_free_bytes=None,
    bootable=False,
)
need = m.need


def volume(n):
    need(type(n) is int and 0 <= n <= 12 * G, "E_VOLUME")
    return dict(
        bytes=n,
        GB=f"{n/D:.6f}",
        GiB=f"{n/G:.8f}",
        deficit_to_10GB_bytes=max(10 * D - n, 0),
        deficit_to_10GiB_bytes=max(10 * G - n, 0),
        deficit_to_11GiB_bytes=max(11 * G - n, 0),
    )


def checked(rows, bank):
    for a, b in rows:
        need(type(a) is int and type(b) is int and bank[0] <= a < b <= bank[1], "E_BANK")
    need(m.total(rows) == sum(b - a for a, b in rows), "E_OVERLAP")
    return m.merge(rows)


def basis():
    src = rec.parse_json(rec.read_bytes(ROOT / "reports/memory/source-delta.json"))
    stable = json.dumps(src, sort_keys=True, separators=(",", ":")).encode()
    need(
        rec.digest(stable) == STATIC
        and src["kind"] == "locked-source-only"
        and src["device_verified"] is False,
        "E_BUDGET_PIN",
    )
    p = sim.policy()
    lo, main, high = p["banks"]
    fixed = [m.interval(r) for r in src["nodes"] if not r["disabled"] and "start" in r]
    descriptors = [m.interval(r) for r in src["descriptor_table"]]
    gaps = m.subtract([lo], fixed + descriptors)
    need(
        gaps == [m.interval(r) for r in src["bank0_unclassified"]]
        and len(gaps) == 15
        and m.total(gaps) == src["bank0_unclassified_bytes"],
        "E_GAPS",
    )
    low = m.intersect(p["ceiling"], [lo])
    core = m.intersect(p["ceiling"], [main])
    need(
        len(low) == 4
        and len(core) == 1
        and low + core == p["ceiling"]
        and not m.intersect(p["ceiling"], [high]),
        "E_BASE",
    )
    return src, p, low, core, gaps


def review_public(src, p):
    if __package__:
        from . import mu_dynamic_reference as ref, mu_dynamic_native as native, source_memory as sm
    else:
        import mu_dynamic_reference as ref, mu_dynamic_native as native, source_memory as sm
    rows = json.loads((ROOT / "repo-lock.json").read_text("utf8"))
    need(json.loads(json.dumps(sm.re_extract(rows))) == src, "E_STATIC_REEXTRACT")
    check = native.locked(ref.SLUG, ref.COMMIT, ref.REVIEW)
    facts = tomllib.loads(check["target.toml"])
    stock = json.loads(check["fixtures/o80.json"])
    observed = facts["observed"]["memtotal_kib"]
    need(
        f"{observed:,} KiB" in check["docs/inspection.md"]
        and facts["verification"]["live_memory_map_checked"] is False
        and facts["device"]["ram_gib"] == 12
        and facts["device"]["storage_gb"] == 512
        and facts["firmware"]["build"] == stock["build"]
        and type(observed) is int
        and 11 * G < observed * 1024 <= 12 * G,
        "E_OBSERVATION_SCOPE",
    )
    change, _, _ = ref.scope(p, stock, src)
    extra = [m.interval(q) for q in change["xhee_old_only"]]
    need(m.total(extra) == 24 * M and change["authorized_increment_bytes"] == 0, "E_XHEE")
    info = dict(
        source=ref.SLUG,
        sha=ref.COMMIT,
        scope="other Android host, no live address map",
        published_android=volume(observed * 1024),
        firmware=stock["build"],
        excess_over_raw_bank0_plus_bank1_bytes=observed * 1024 - m.total(p["banks"][:2]),
        mapped_bank2_bytes=None,
        transferable_to_xnu=False,
    )
    return extra, info


def study(low, main, page, banks, oracle=None):
    """No allocations, probes or ADT files. Yield only aggregate counts for comparison."""
    need(type(page) is int and page in m.PAGES and len(banks) == 3, "E_STUDY")
    low = checked(low, banks[0])
    main = checked(main, banks[1])
    need(len(main) == 1 and main[0][0] % w.BLOCK == 0, "E_ONE_RUN")
    static = m.total(m.align(main + low, page))
    raw = m.total(main + low)
    model = w.model(main, low, page, layout_used=128 * M, offset=0, dram_bounds=(0, banks[1][1]))
    base = model["window_start"]
    size = model["window_bytes"]
    need(base == main[0][0] and main[0][1] <= base + size <= banks[1][1], "E_BOUNDARY")
    rows = [(a, b, 7, 8, "arithmetic-negative-only") for a, b in low + main]
    logical = m.total(m.align(main, page))
    filtered = tables.outside(rows, base, size, 64)
    need(
        not m.subtract(filtered, low)
        and m.total(filtered) == model["outside"]["eligible"]
        and model["window_eligible"] == logical,
        "E_OUTSIDE_CHECK",
    )
    # Independent 64 KiB cell count. Adjacent pieces must be merged first.
    sizes = []
    for a, b in low:
        amount = max(0, (b // 65536 - (a + 65535) // 65536) * 65536)
        if amount >= M:
            sizes.append(amount)
    sizes.sort(reverse=True)
    losses = {}
    for slot in SLOTS:
        kept = tables.outside(rows, base, size, slot)
        want = sum(sizes[:slot])
        need(m.total(kept) == want and len(kept) == min(slot, len(sizes)), "E_TABLE_RANK")
        if oracle is not None:
            oracle(rows, base, size, model["head_bytes"], slot)
        losses[str(slot)] = dict(retained_bytes=want, lost_to_slots_bytes=sum(sizes) - want)
    n = logical + m.total(filtered)
    need(
        n <= static <= raw
        and model["eligible_before_kernel_overhead"] == n
        and m.total(m.subtract(m.align(low, page), filtered)) == static - n,
        "E_BUDGET",
    )
    return dict(
        arithmetic=volume(static),
        after_loader_shape=volume(n),
        bank0_after_filter_bytes=m.total(filtered),
        bank1_aligned_bytes=logical,
        unaligned_bytes=raw - static,
        additional_low_filter_bytes=static - n,
        required_low_slots=len(sizes),
        slot_sensitivity=losses,
        partial_metadata_bytes=model["partial_metadata_bytes"],
        no_bank2=True,
        authorized_increment_bytes=0,
    )


def oracle_host():
    if __package__:
        from . import uefi_objects as u, boot_table_oracle as t
    else:
        import uefi_objects as u, boot_table_oracle as t
    u.verify_local()
    lib = t.c.CDLL(str(u.BUILD / "X64/compare.dll"))
    fn = lib.jh_darwin_tables
    c = t.c
    fn.argtypes = [
        c.POINTER(t.Desc),
        c.c_size_t,
        c.POINTER(t.U),
        c.POINTER(t.U),
        c.POINTER(c.c_uint8),
        c.POINTER(c.c_uint8),
    ]
    fn.restype = c.c_int

    def check(rows, base, size, head, slots):
        need(
            t.compare(fn, rows, base, size, head, 0, 4 * G, 256 * M, 64, slots) == 0,
            "E_UNEXPECTED_COMPRESSION",
        )

    return check


def analyze(sources=False):
    src, p, low, core, gaps = basis()
    dx = [(p["heap"], p["main"])]
    sets = {
        "base": (low, core),
        "low_gaps": (low + gaps, core),
        "heap_and_gaps": (low + gaps, core + dx),
    }
    other = oracle = None
    if sources:
        extra, other = review_public(src, p)
        sets["all_three"] = (low + gaps + extra, core + dx)
        oracle = oracle_host()
    results = {}
    for page in m.PAGES:
        cases = {k: study(l, h, page, p["banks"], oracle) for k, (l, h) in sets.items()}
        base = cases["base"]
        n = base["after_loader_shape"]["bytes"]
        need(n == src["counterfactuals"][str(page)]["static_no_heap"]["bytes"], "E_BASELINE")
        need(
            all(q["after_loader_shape"]["bytes"] < 10 * G for q in cases.values()), "E_TARGET_DRIFT"
        )
        # Negative control only. No released/fictional address is ever emitted as a candidate.
        entire_low = m.total([p["banks"][0]]) + base["bank1_aligned_bytes"]
        need(entire_low < 11 * G, "E_LOW_TEST")
        loss = [
            dict(
                label=f"Bank0-{i+1}",
                portion_bytes=b - a,
                remaining_before_overhead=volume(n - (b - a)),
            )
            for i, (a, b) in enumerate(low)
        ]
        results[str(page)] = dict(
            cases=cases,
            bank0_loss_if_missing=loss,
            full_low_negative=volume(entire_low),
            main_without_low=volume(base["bank1_aligned_bytes"]),
        )
    return dict(
        **BLOCKED,
        status="blocked",
        kind="host-geometry-only",
        page_results=results,
        benchmark="stable near 10 GiB; no numeric pass without real observation",
        static_source=STATIC,
        android_context=other,
        host_header_comparisons=(len(sets) * len(SLOTS) * 2 if sources else 0),
        scope="no dynamic pools or kernel costs deducted",
        device_acceptance=None,
    )


def render(result):
    item = result["page_results"]["16384"]
    measured = item["cases"]["base"]["after_loader_shape"]
    a = measured["bytes"]
    lines = [
        "# 12 GB 版的内存目标与上限",
        "",
        f"按 16 KiB 页，静态模型有 {a:,} 字节，写成十进制为 **{a/D:.6f} GB**，按二进制为 **{a/G:.8f} GiB**。"
        f"距十进制 10 GB 还差 {10*D-a:,} 字节，距 10 GiB 还差 {(10*G-a)/M:.6f} MiB。"
        "只是同一批字节的两种单位。两种记法都没有计入真实的动态分配、内核接管失败及运行期开销。",
        "",
        "目标是接近 10 GiB 且长期稳定。未为“接近”擅设达标阈值。只在取得同一次启动的最终交接和重复运行证据后评估。"
        "保留区、未知归属、DMA 和页表检查不放宽。XNU 实际接管量、空闲量、额外许可仍分别为未知、未知、0 B。",
        "",
        "## 逐层复算",
        "",
        "基线只取共同支持的 Bank0 四段和扣除堆的 Bank1。其余行都是缺少许可的极端假设，用来检验上限。"
        "只对两档页长完整页计数，低地址另按当前保守路径向内收缩至 64 KiB 整数倍，每段至少 1 MiB。"
        "窗口沿用 128 MiB 合成布局、0 偏移、64 个低地址槽，不回收启动服务或帧缓冲。",
        "",
        "| 页长 | 条件 | 纯区间上界 GiB | 表筛选后 GB | 表筛选后 GiB | 距 10 GiB 差 MiB | 距 11 GiB 差 MiB | 低区槽数 |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    labels = {
        "base": "静态基线",
        "low_gaps": "假设再计入 15 段间隙",
        "heap_and_gaps": "再假设 128 MiB 堆全部释放",
        "all_three": "再假设 XHEE 差量 24 MiB 全部释放",
    }
    for page, r in result["page_results"].items():
        for name, k in r["cases"].items():
            v = k["after_loader_shape"]
            lines.append(
                f'| {int(page)//1024} KiB | {labels[name]} | {k["arithmetic"]["GiB"]} | {v["GB"]} | '
                f'{v["GiB"]} | {v["deficit_to_10GiB_bytes"]/M:.7f} | {v["deficit_to_11GiB_bytes"]/M:.7f} | '
                f'{k["required_low_slots"]} |'
            )
    lines += [
        "",
        "## 优先保住现有四段",
        "",
        "每行独立假设只丢失其中一段。下面是 16 KiB 页、其他条件不变的主机算例。"
        "四段合计 1,531.4375 MiB，已经包含在基线中。少于四个槽时，仍然只保留可容纳的范围。",
        "",
        "| 源表顺序 | 对应 MiB | 缺这一段时 GB | 缺这一段时 GiB |",
        "|---|---:|---:|---:|",
    ]
    for i, r in enumerate(item["bank0_loss_if_missing"]):
        v = r["remaining_before_overhead"]
        lines.append(f'| {i+1} | {r["portion_bytes"]/M:.4f} | {v["GB"]} | {v["GiB"]} |')
    lines += [
        "",
        f'只保留主区的算例为 {item["main_without_low"]["GiB"]} GiB。'
        f"即使错误地假定整个 3 GiB 低区都可用，维持本轮 Bank1 的起点与尾部保护，距 11 GiB 仍差 "
        f'{item["full_low_negative"]["deficit_to_11GiB_bytes"]/M:.6f} MiB。'
        "此算例不形成任何可交接地址。Bank2 已包含在 12 GiB 假设中，当前不具备高位接管及所有权证据。",
        "",
    ]
    if result["android_context"]:
        pub = result["android_context"]
        lines += [
            f'[同规格社区 Android 记录](https://github.com/{pub["source"]}/blob/{pub["sha"]}/docs/inspection.md) '
            f'报告 {pub["published_android"]["bytes"]//1024:,} KiB，即 {pub["published_android"]["GiB"]} GiB。'
            f'它超过本模型未扣任何保留的 Bank0 加 Bank1 总量 {pub["excess_over_raw_bank0_plus_bank1_bytes"]/M:.6f} MiB。'
            "该记录没有实时物理图。只能看出两种口径之间有缺口，无法给其中任何一页确定 Bank2 归属，亦不能推算 macOS 可用量。",
            "",
            f"使用 [Mu 头文件和 DarwinBoot 的 x64 对照库](../../uefi-units/summary.md) 复核 "
            f'{result["host_header_comparisons"]} 张表。每档同时比较 10 种低地址表容量、实际保留段和填充。'
            "页元数据估算单列，和早期预留空间可能重合，不重复扣减。",
            "",
        ]
    stem = "sources" if result["android_context"] else "offline"
    return "\n".join(
        lines
        + [
            f"[全部数值]({stem}.json) · [源码对照](../source-delta.md) · [动态池](../dynamic/pools/summary.md) · [内核边界](../../../docs/kernel-memory.md)",
            "",
        ]
    )


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--sources", action="store_true")
    opt = a.parse_args()
    stem = "sources" if opt.sources else "offline"
    rec.publish(OUT, stem, dict(**BLOCKED, status="incomplete"), "# 内存复算未完成\n")
    result = analyze(opt.sources)
    rec.publish(OUT, stem, result, render(result))
    print(stem, result["host_header_comparisons"], "comparisons, Bank2 +0")
    for page, r in result["page_results"].items():
        print(page, r["cases"]["base"]["after_loader_shape"])


if __name__ == "__main__":
    main()
