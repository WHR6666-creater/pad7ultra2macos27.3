"""Synthetic pressure tests of ten O80 reservations using real DTS sizes and
allowed windows. Nothing here is a firmware allocator or an address proposal.
"""

from collections import Counter
import subprocess
import argparse
import hashlib
import json
import random
import sys

if __package__:
    from . import mu_dynamic as mu
    from .os_records import publish
else:
    import mu_dynamic as mu
    from os_records import publish

m, M, G = mu.m, mu.M, mu.G
OUT = mu.OUT / "pools"
DYNAMIC = "7432e50e276867a2afa05d9ee65cc672af5c4834c50165428b20613ba57c08ba"
FIXED = "3de897d234c040ef14157e483e792a8ea0e0411611767e0566e975c76df75c8d"
SEED = 8051262


def fingerprint(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def inputs():
    d = json.loads((mu.ROOT / "reports/memory/source-delta.json").read_text("utf8"))
    active = [x for x in d["nodes"] if x["disabled"] is False]
    held = [(x["start"], x["end"]) for x in active if "start" in x]
    dyn = [x for x in active if "size" in x]
    m.need(
        len(active) == 36 and fingerprint(held) == FIXED and fingerprint(dyn) == DYNAMIC,
        "E_POOL_INPUT",
    )
    restricted = [x for x in dyn if x["allocation_window"][1] <= 4 * G]
    free = [x for x in dyn if x not in restricted]
    m.need(
        sum(x["size"] for x in restricted) == 155 * M and sum(x["size"] for x in free) == 656 * M,
        "E_POOL_BUDGET",
    )
    return held, restricted, free


def take(runs, req, where, rng=None):
    """Place a *test* interval in disjoint already-candidate space, optionally
    drawing from all aligned starts equally. No unclassified space is used.
    """
    a = req["alignment"] or (16 << 10)
    size = req["size"]
    m.need(
        a > 0 and not a & (a - 1) and size > 0 and where in ("first", "last", "draw"),
        "E_POOL_REQUEST",
    )
    slots = []
    for lo, hi in m.intersect(runs, [tuple(req["allocation_window"])]):
        first = (lo + a - 1) // a * a
        count = (hi - size - first) // a + 1
        if count > 0:
            slots.append((first, count))
    n = sum(q for _, q in slots)
    m.need(n > 0, "E_POOL_PLACEMENT")
    index = 0 if where == "first" else (n - 1 if where == "last" else rng.randrange(n))
    for start, count in slots:
        if index < count:
            lo = start + index * a
            area = (lo, lo + size)
            return area, m.subtract(runs, [area])
        index -= count
    raise ValueError("E_POOL_INDEX")


def place(p, low, high, case, rng=None):
    lowruns = m.intersect(p["ceiling"], [p["banks"][0]])
    highruns = m.intersect(p["ceiling"], [p["banks"][1]])
    if case == "middle":
        highruns = m.intersect(highruns, [(p["main"] + 4 * G, p["banks"][1][1])])
    if case == "head":
        highruns = m.intersect(highruns, [(p["main"] + 512 * M, p["banks"][1][1])])
    m.need(case in ("middle", "head", "tail", "draw", "all_low"), "E_POOL_CASE")
    result = {}
    for req in sorted(low, key=lambda x: -x["size"]):
        result[req["name"]], lowruns = take(lowruns, req, "first")
    for req in sorted(high, key=lambda x: -x["size"]):
        if case == "all_low":
            result[req["name"]], lowruns = take(lowruns, req, "first")
        else:
            direction = "last" if case == "tail" else ("draw" if case == "draw" else "first")
            result[req["name"]], highruns = take(highruns, req, direction, rng)
    ranges = list(result.values())
    m.need(
        len(result) == 10
        and not m.subtract(ranges, p["ceiling"])
        and m.total(m.merge(ranges)) == 811 * M,
        "E_POOL_OVERLAP",
    )
    return result


def make(p, held, reqs, locations, before):
    """Compare matching placements with/without early reg promotion.
    No source board DTB is ever modified. Physical records remain in RAM.
    """
    m.need(type(before) is bool and set(locations) == {v["name"] for v in reqs}, "E_POOL_BIND")
    promote = {k for k, (a, _) in locations.items() if before and a >= p["main"]}
    m.need(len(promote) <= 6 and len(held) == 26, "E_POOL_COUNT")
    pending = {
        r["name"]: dict(allowed=r["allocation_window"], bytes=r["size"], alignment=r["alignment"])
        for r in reqs
    }
    blob, efi, meta = mu.fixture(
        p,
        dict(name="pools-" + ("before-" if before else "after-") + fingerprint(locations)[:16]),
        fixed=held,
        unresolved=pending,
    )
    nodes, rsv = mu.fdt.parse_dtb(blob)
    body = {path: dict(n.props) for path, n in nodes.items()}
    for r in reqs:
        name = r["name"]
        path = "/reserved-memory/" + name
        attrs = body[path]
        a, b = locations[name]
        lo, hi = r["allocation_window"]
        m.need(
            b - a == r["size"] and lo <= a < b <= hi and not a % (r["alignment"] or 16384),
            "E_TEST_PLACEMENT",
        )
        if name in promote:
            attrs.clear()
            attrs["reg"] = mu.u64(a, b - a)
        else:
            meta["dynamic"][path] = dict(
                start=a,
                size=b - a,
                source=meta["source"],
                capture_id=meta["capture_id"],
                firmware=meta["firmware"],
            )
        if r["no_map"]:
            attrs["no-map"] = b""
        if r["reusable"]:
            attrs["reusable"] = b""
    dtb = mu.build_dtb(body, rsv)
    meta["dtb"]["sha256"] = hashlib.sha256(dtb).hexdigest()
    return dtb, efi, meta


def check(p, data, locations, before):
    r = mu.evaluate(p, data, mu.observation(p, *data))
    m.need(r["status"] == "synthetic-only", str(r.get("reasons")))
    remaining = m.subtract(p["ceiling"], list(locations.values()))
    high = [a for a, _ in locations.values() if a >= p["main"]]
    end = min(high) if before and high else p["banks"][1][1] - mu.GUARD
    m.need(r["mu_end"] == hex(end), "E_INDEPENDENT_CAP")
    results = {}
    for pg in m.PAGES:
        view = r["pages"][str(pg)]
        expected = m.align(m.intersect(remaining, [(0, end)]), pg)
        actual = [m.interval(x) for k in m.BANKS for x in view["banks"][k]["ranges"]]
        m.need(
            actual == expected
            and view["handoff_candidate_bytes"] == m.total(expected)
            and not view["banks"]["Bank2"]["bytes"],
            "E_POOL_CROSSCHECK",
        )
        lost = m.total(m.align(p["ceiling"], pg)) - m.total(expected)
        m.need(lost == 811 * M + view["loss_from_contiguous_cut_bytes"], "E_DOUBLE_COUNT")
        results[str(pg)] = dict(
            synthetic_candidate_bytes=m.total(expected),
            bank0_remaining_bytes=view["banks"]["Bank0"]["bytes"],
            bank1_remaining_bytes=view["banks"]["Bank1"]["bytes"],
            additional_loss_from_clipping_bytes=lost - 811 * M,
            loader_model=view["loader_model"],
            loader_reason=view["loader_reason"],
            loader_eligible_bytes=view["eligible_before_kernel_overhead"],
        )
    return results


def collect(native=False):
    p = mu.policy()
    held, l, h = inputs()
    results = {}
    rng = random.Random(SEED)
    if native:
        if __package__:
            from . import mu_dynamic_native as nat
        else:
            import mu_dynamic_native as nat
        nat.checked_header(p)
        dll = nat.build()
    n = 0
    rejects = []
    outcomes = {str(pg): {k: Counter() for k in ("late_resolved", "early_fixed")} for pg in m.PAGES}
    for case, count in (("all_low", 1), ("tail", 1), ("middle", 1), ("head", 1), ("draw", 64)):
        for i in range(count):
            locations = place(p, l, h, case, rng)
            result = {}
            for before in (False, True):
                data = make(p, held, l + h, locations, before)
                cap = min(
                    (a for a, _ in locations.values() if a >= p["main"]), default=p["banks"][1][1]
                )
                if before and cap <= p["main"] + 256 * M:
                    try:
                        mu.geometry(p, data[0])
                    except ValueError as e:
                        m.need(str(e) == "E_NO_MAIN", "E_REJECT_REASON")
                    else:
                        raise ValueError("E_MISSING_REFUSAL")
                    if native:
                        blob = data[0]
                        out = (nat.U * 3)()
                        ok = dll.mu_dynamic_oracle(
                            (nat.Byte * len(blob)).from_buffer_copy(blob), len(blob), out
                        )
                        m.need(ok == 0, "E_MU_EXPECTED_FALSE")
                    for pg in m.PAGES:
                        outcomes[str(pg)]["early_fixed"]["E_NO_MAIN"] += 1
                    rejects.append(
                        {"case": case, "index": i, "reason": "E_NO_MAIN", "candidate_bytes": None}
                    )
                    continue
                rows = check(p, data, locations, before)
                if case == "draw":
                    for pg in m.PAGES:
                        entry = rows[str(pg)]
                        reason = entry["loader_reason"] or entry["loader_model"]
                        outcomes[str(pg)]["early_fixed" if before else "late_resolved"][reason] += 1
                if native:
                    nat.compare(dll, p, data)
                result["early_fixed" if before else "late_resolved"] = rows
                n += 1
            if "early_fixed" not in result:
                m.need(case == "draw", "E_NAMED_SCENARIO")
                continue
            for pg in m.PAGES:
                m.need(
                    result["early_fixed"][str(pg)]["synthetic_candidate_bytes"]
                    <= result["late_resolved"][str(pg)]["synthetic_candidate_bytes"],
                    "E_POOL_MONOTONE",
                )
            if case != "draw":
                results[case] = result
    m.need(
        all(sum(st.values()) == 64 for phases in outcomes.values() for st in phases.values()),
        "E_POOL_RUN_COUNT",
    )
    return dict(
        random_outcomes=outcomes,
        kind="synthetic",
        scope="all 10 requests drawn only from the five candidate spans",
        fixed_count=len(held),
        dynamic_count=len(l + h),
        low_required_mib=155,
        flexible_mib=656,
        cases=results,
        random_pairs=64,
        seed=SEED,
        trees=n + len(rejects),
        rejected=rejects,
        comparisons=n * 2,
        native_replay=native,
        source_fingerprint=DYNAMIC,
        device_verified=False,
        status="blocked",
        authorized_increment_bytes=0,
        bank2_claimed_bytes=0,
        handoff_candidate_bytes=None,
        xnu_owned_bytes=None,
        runtime_free_bytes=None,
    )


def render(r):
    rows = [
        "# 动态池占用与截断敏感性",
        "",
        "**全部为人为放置的离线对照。实际地址未知，交接量、内核接管量和空闲量仍然未知。**",
        "",
        "读取已锁定的 26 项静态排除和 10 项动态请求。Wi-Fi 三项与 NPU 共 155 MiB 限于低地址。"
        "其余六项共 656 MiB。只为测试，假设十项同时活跃且从已有候选区取走互不重叠的整页。"
        "有对齐要求的沿用设备树，其余按 16 KiB 构造。不把可复用池视为可随意回收。",
        "",
        "同一位置分别模拟在 Mu 运行后才明确分配，或在 Mu 解析前已经以固定 reg 出现在主区内。"
        "前者按实际交集扣除，后者还可能从最早保留处截短整个主区。下表使用 4 KiB 页。",
        "",
        "| 合成位置 | 后确定 GiB | 早固定 GiB | 截断额外损失 MiB | 早固定加载器窗口 |",
        "|---|---:|---:|---:|---|",
    ]
    for k, label in (
        ("all_low", "全在低位"),
        ("tail", "六项在主区尾部"),
        ("middle", "六项从主区内 4 GiB 处开始"),
        ("head", "六项从主区内 512 MiB 处开始"),
    ):
        x = r["cases"][k]
        a = x["late_resolved"]["4096"]
        b = x["early_fixed"]["4096"]
        loader = b["loader_reason"] or "仅几何检查通过"
        rows.append(
            f'| {label} | {a["synthetic_candidate_bytes"]/G:.6f} | {b["synthetic_candidate_bytes"]/G:.6f} | {b["additional_loss_from_clipping_bytes"]/M:.6f} | {loader} |'
        )
    rows.extend(
        [
            "",
            "说明中的位置是相对量，未生成可下发的设备树、内存地图或再分配配置。"
            "若请求未生效或已落在其他排除区，重复减去 811 MiB 会低估候选量。"
            "反过来，直接用 9.308 GiB 作为当前可用量会忽略这些待定位区域。",
            "",
            f'另测 {r["random_pairs"]} 对固定种子样本，合计 {r["trees"]} 棵合成树。{len(r["rejected"])} 个早固定场景剩余主区不超过 256 MiB，上游纯解析函数返回失败，本地校验因此拒绝，不给候选值。固件外层仍可能使用缓存或默认值，本地不采用这些回退。其余完成 {r["comparisons"]} 组页粒度对照。'
            "每组同时校验上限、逐段区间、截断损失守恒、Bank2 零计入。"
            "较小的主区仍可能触发加载器窗口阻断。实际载荷、最终 EFI 权限与页元数据成本尚未计入。",
            "",
        ]
    )
    rows += [
        "## 随机样本的窗口筛选",
        "",
        "每种页长下，两阶段各有 64 棵树。model-only 只表示几何模拟可行。E_WINDOW_INPUT 表示主区未达到窗口模型要求，E_WINDOW_OUTSIDE_DRAM 表示窗口超出声明范围。E_NO_MAIN 单列在解析阶段。",
        "",
        "| 页长 B | 位置确定时间 | 窗口模拟通过 | 主区不足 | 超出声明范围 | 解析拒绝 |",
        "|---:|---|---:|---:|---:|---:|",
    ]
    for pg, phases in r["random_outcomes"].items():
        for key, hist in phases.items():
            name = "早固定" if key == "early_fixed" else "后确定"
            rows.append(
                f'| {pg} | {name} | {hist.get("model-only",0)} | {hist.get("E_WINDOW_INPUT",0)} | {hist.get("E_WINDOW_OUTSIDE_DRAM",0)} | {hist.get("E_NO_MAIN",0)} |'
            )
    return "\n".join(rows) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--native", action="store_true")
    native = ap.parse_args().native
    name = "native" if native else "summary"
    publish(OUT, name, m.blocked("incomplete"), "# 正在复核，暂无本轮可用结果\n")
    try:
        result = collect(native)
        publish(OUT, name, result, render(result))
        print(
            result["trees"], "synthetic DTBs,", result["comparisons"], "page checks, native", native
        )
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OSError,
        subprocess.SubprocessError,
    ) as err:
        publish(OUT, name, m.blocked("E_PRESSURE_CHECK"), "# 复核未通过\n")
        print(type(err).__name__, str(err)[:150], file=sys.stderr)
        raise SystemExit(2)
