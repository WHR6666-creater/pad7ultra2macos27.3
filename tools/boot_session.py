"""Check a detached, deidentified BootArgs+ADT handoff against the same Mu/XNU record."""

from pathlib import Path
import argparse, stat

if __package__:
    from . import boot_view as bv, handoff_record as hr, boot_tables as tables, xnu_outside as xo
else:
    import boot_view as bv, handoff_record as hr, boot_tables as tables, xnu_outside as xo
w, m, inp, r, mu, xa = bv.w, bv.m, hr.inp, hr.records, hr.mu, hr.xa
check = m.need
OUT = mu.ROOT / "reports/boot-session"
SCHEMA = "jinghu-darwinboot-view-v1"
NAMES = ("boot-args.redacted", "chosen.adtview", "before.efi-record", "auto.efi-record")
FAIL = dict(
    device_verified=False,
    bootable=False,
    provenance_proven=False,
    authorized_increment_bytes=0,
    actual_device_bytes=None,
    actual_free_bytes=None,
    bank2_claimed_bytes=0,
)
expected_fields = (
    "kernel_va",
    "kernel_end_va",
    "kernel_pa",
    "top_pa",
    "tree_length",
    "excluded_slots",
    "outside_slots",
    "gop",
)


def efi(data, meta):
    stride = meta["descriptor_size"]
    items = list(mu.fdt.efi_ranges(data, meta))
    check(len(items) * stride == len(data), "E_DUP_DESCRIPTOR")
    check(
        all(
            t < len(mu.fdt.EFI_NAMES) and (t not in (1, 2, 7) or (attr & 8 and not attr & ~0x1001F))
            for a, b, t, attr, why in items
        ),
        "E_DESCRIPTOR",
    )
    return items


def candidate(before, va, window, head, floor):
    """Recompute the first ranked contiguous head in a pre-allocation EFI map."""
    free = [(a, b) for a, b, t, _, _ in before if t == 7]
    runs = [(a, b) for a, b, t, _, _ in before if t in (1, 2, 7)]
    choices = []
    for a, b in free:
        if a > m.MAX - 2 * w.BLOCK or b <= floor:
            continue
        first = w.round_up(max(a, floor), w.BLOCK) + va % w.BLOCK
        if first >= b or first + window > m.MAX or m.subtract([(first, first + head)], free):
            continue
        n = m.total(m.intersect(runs, [(first, first + window)]))
        choices.append((-n, first))
    check(choices, "E_CONTIGUOUS")
    return min(choices)[1]


def derive(raw, blobs, anchor, side, files, expected, kind):
    """Return normalized inputs only after verifying both detached envelopes."""
    check(
        type(side) is bytes
        and 0 < len(side) <= r.MAX_BYTES
        and r.digest(side) == inp.sha(expected),
        "E_BOOT_MANIFEST",
    )
    doc = r.parse_json(side)
    xa.fields(
        doc,
        (
            "schema",
            "identity",
            "record_sha256",
            "stage",
            "files",
            "selection",
            "layout",
            "xnu_outside",
        ),
        "E_BOOT_FIELDS",
    )
    check(
        doc["schema"] == SCHEMA
        and doc["stage"] == "accepted-efi-map"
        and doc["selection"] in ("config", "automatic")
        and doc["record_sha256"] == anchor,
        "E_BOOT_BINDING",
    )
    xa.fields(doc["files"], NAMES, "E_BOOT_FILES")
    xa.fields(files, NAMES, "E_BOOT_FILES")
    for name in NAMES:
        val = files[name]
        check(
            type(val) is bytes
            and 0 < len(val) <= r.MAX_BYTES
            and r.digest(val) == inp.sha(doc["files"][name]),
            "E_BOOT_DIGEST",
        )
    ident, hashes = inp.manifest(raw, blobs, anchor, kind, False)
    xa.same(ident, doc["identity"], "E_BOOT_ID")
    meta = r.parse_json(blobs["snapshot.json"])
    vals, clock = inp.provenance(ident, hashes, r.parse_json(blobs["trace.json"]), meta, False)
    slots, counters = hr.memory.candidates(ident, blobs, vals)
    xnu = r.parse_json(blobs["xnu.json"])
    accounting = xa.reconcile(
        ident,
        slots,
        inp.chain(ident, hashes),
        clock,
        xnu,
        hashes["xnu.json"],
        r.parse_json(blobs["free.json"]),
    )
    if kind == "capture":
        inp.sources()
    p = mu.policy()
    lo, main, _ = p["banks"]
    layout = doc["layout"]
    xa.fields(layout, expected_fields, "E_LAYOUT")
    for k in expected_fields[:-1]:
        bv.uint(layout[k], "E_LAYOUT_UINT")
    page = ident["page_size"]
    mode = layout["gop"]
    video = bv.gop.validate(mode)
    gop_range = [(mode["base"], video["end_exclusive"])]
    live = {
        k: [m.interval(row) for row in meta["live"] if row["owner"] == k]
        for k in ("kernel", "display")
    }
    check(
        len(live["kernel"]) == 1
        and not m.subtract(gop_range, live["display"])
        and not m.subtract(gop_range, [lo]),
        "E_DISPLAY_OWNER",
    )
    areas = r.parse_json(r.read_bytes(mu.ROOT / "reports/memory/source-delta.json"))[
        "descriptor_table"
    ]
    display = [
        m.interval(dict(start=v["start"], end=v["end"]))
        for v in areas
        if v["name"] == "Display Reserved"
    ]
    check(len(display) == 1 and not m.subtract(live["display"], display), "E_DISPLAY_REGION")
    start, end = live["kernel"][0]
    check(
        start == layout["kernel_pa"]
        and layout["top_pa"] > start
        and end <= vals[0]
        and not m.subtract([(start, end)], p["ceiling"])
        and not m.intersect(
            [(start, end)],
            [
                (start_, start_ + size)
                for start_, size in ((v["start"], v["size"]) for v in meta["dynamic"].values())
            ],
        ),
        "E_LIVE_HEAD",
    )
    # Prove the head independently, before adding it back solely for coverage.
    # Reconstruct the reserved-memory exclusions without the one live owner.
    minus_kernel = {**meta, "live": [v for v in meta["live"] if v["owner"] != "kernel"]}
    scratch = mu.fdt.to_snapshot(blobs["live.dtb"], blobs["efi.bin"], minus_kernel)
    forbidden = [m.interval(v) for v in scratch["exclude"] if not v["reason"].startswith("efi:")]
    check(not m.intersect(forbidden, [(start, end)]), "E_HEAD_RESERVED")
    before = efi(files[NAMES[2]], meta["efi"])
    probe = efi(files[NAMES[3]], meta["efi"])
    after = efi(blobs["efi.bin"], meta["efi"])
    tables.agreement(before, probe, after, (start, end), p["banks"], vals[0], gop_range)
    config, floor, raw_ex, raw_out = bv.parse_projection(files[NAMES[1]])
    check(
        len(raw_ex) == 16 * layout["excluded_slots"]
        and len(raw_out) == 16 * layout["outside_slots"],
        "E_TABLE_LAYOUT",
    )
    check(
        m.align(tables.eligible(after, (7,)), page) == m.merge(slots["Bank0"] + slots["Bank1"]),
        "E_UNACCOUNTED_FREE",
    )
    # Reject unaccounted loader spans even if too small for an outside slot.
    declared = [m.interval(row) for row in meta["live"] if row["owner"] in ("kernel", "loader")]
    map_start = meta["efi"]["start"]
    map_end = map_start + len(blobs["efi.bin"])
    for a, b, t, attr, _ in after:
        if t == 2 and a == map_start and map_end <= b and b - a <= r.MAX_BYTES:
            continue  # EFI map allocation, never added to the allowed ranges.
        if t in (1, 2):
            check(not m.subtract([(a, b)], declared), "E_LOADER_OWNER")
    auto = int(doc["selection"] == "automatic")
    dynamic = w.auto_size([(a, b) for a, b, t, _, _ in probe if t in (1, 2, 7)], config)
    size = dynamic if auto else config
    check(
        start == candidate(before, layout["kernel_va"], size, end - start, floor), "E_WINDOW_RANK"
    )
    allowed = m.merge([*slots["Bank0"], *slots["Bank1"], (start, end)])
    dram, _kept = xo.parse(doc["xnu_outside"])
    obs = dict(
        **layout,
        dram_base=dram[0],
        dram_bytes=dram[1] - dram[0],
        allocation_end=end,
        low_end=lo[1],
        main_start=main[0],
        main_end=main[1],
        expected_window=size,
        page_size=page,
        automatic=auto,
    )
    return dict(
        inputs=(files[NAMES[0]], files[NAMES[1]], obs, allowed),
        selection=doc["selection"],
        config=config,
        dynamic=dynamic,
        outside=doc["xnu_outside"],
        candidate_bytes=counters["candidate_bytes"],
        xnu=[m.interval(v) for v in xnu["ranges"]],
        accounting=accounting,
        after=after,
    )


def compare(prepared):
    args, view, obs, allowed = prepared["inputs"]
    checked, retained, external = bv.review(args, view, obs, allowed)
    _, _, exclude_table, outside_table = bv.parse_projection(view)
    pa = obs["kernel_pa"]
    size = checked["window"]
    holes = bv.rows(exclude_table, pa, pa + size, 4096)
    check(
        holes == tables.exclusions(prepared["after"], pa, size, len(exclude_table) // 16)
        and external == tables.outside(prepared["after"], pa, size, len(outside_table) // 16),
        "E_LOADER_TABLE_MISMATCH",
    )
    # Even a conservative projection may not disclose any range outside what
    # the final EFI map and the XNU physical aperture support.
    final = [(a, b) for a, b, t, _, _ in prepared["after"] if t in (1, 2, 7)]
    check(not m.subtract(retained, final), "E_FINAL_HOLE")
    low_managed = m.intersect(prepared["xnu"], [(0, pa)])
    counted, adopted = xo.account(obs["page_size"], pa, external, low_managed, prepared["outside"])
    upper = [(a, b) for a, b in external if a >= pa + size]
    check(
        counted["raw_bytes"] == checked["outside"] and counted["ignored_bytes"] >= m.total(upper),
        "E_OUTSIDE",
    )
    not_head = m.subtract([*retained, *adopted], [(obs["kernel_pa"], obs["allocation_end"])])
    check(not m.subtract(prepared["xnu"], not_head), "E_XNU_WINDOW")
    amount = m.total(not_head)
    managed = prepared["accounting"]["managed_bytes"]
    check(managed <= amount <= prepared["candidate_bytes"], "E_COUNT")
    return dict(
        **checked,
        partial_page_loss=checked["actual"] - checked["whole_page_bytes"],
        outside_eligible=counted["eligible_bytes"],
        outside_accounting=counted,
        outside_above=m.total(upper),
        selection=prepared["selection"],
        configured_bytes=prepared["config"],
        automatic_bytes=prepared["dynamic"],
        outside_aperture_bytes=counted["aperture_bytes"],
        after_head_bytes=amount,
        record_managed_bytes=managed,
        record_free_bytes=prepared["accounting"]["free_bytes"],
    )


def blocked(exc):
    return dict(**FAIL, status="blocked", reasons=hr.refusal(exc)["reasons"])


def evaluate(raw, blobs, anchor, side, files, expected, *, kind):
    try:
        check(kind in ("synthetic", "capture"), "E_KIND")
        result = compare(derive(raw, blobs, anchor, side, files, expected, kind))
        return dict(
            **FAIL,
            kind=kind,
            status="synthetic-only" if kind == "synthetic" else "consistent-record",
            comparison=result,
            reasons=[],
        )
    except (
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        RecursionError,
        AttributeError,
        IndexError,
        OSError,
    ) as exc:
        return blocked(exc)


def capture(directory, anchor, expected):
    try:
        raw, blobs = inp.files(directory, anchor, False)
        root = inp._local_root(directory)

        def read(name):
            target = root / name
            info = target.lstat()
            check(
                stat.S_ISREG(info.st_mode)
                and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                "E_BOOT_FILE",
            )
            return r.read_bytes(target)

        side = read("boot-view.json")
        check(r.digest(side) == inp.sha(expected), "E_BOOT_MANIFEST")
        return evaluate(
            raw, blobs, anchor, side, {n: read(n) for n in NAMES}, expected, kind="capture"
        )
    except (
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        RecursionError,
        AttributeError,
        IndexError,
        OSError,
    ) as exc:
        return blocked(exc)


def demo():
    if __package__:
        from . import boot_session_demo as d
    else:
        import boot_session_demo as d
    rows = {}
    for key, params in d.variants():
        result = evaluate(*d.bundle(**params), kind="synthetic")
        check(
            result["status"] == "synthetic-only",
            result.get("reasons", ["E_INTERNAL"])[0] if result["reasons"] else "E_INTERNAL",
        )
        rows[key] = result["comparison"]
    return dict(**FAIL, status="synthetic-only", cases=rows)


def render(data):
    lines = [
        "# 单轮启动交接复算",
        "",
        "所有数字为合成输入。记录中的窗口包含首段占用。窗口外的低地址区另列，Bank2 为零。",
        "",
        "| 组合 | 配置 MiB | 传入 MiB | 排除 MiB | 窗口内 MiB | 额外页损失 KiB | 低区 MiB | 扣除首段后候选 MiB |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key, row in data["cases"].items():
        vals = [
            row[k] / w.M
            for k in (
                "configured_bytes",
                "window",
                "excluded",
                "actual",
                "outside_eligible",
                "after_head_bytes",
            )
        ]
        vals.insert(4, row["partial_page_loss"] / 1024)
        lines.append("| " + key + " | " + " | ".join(f"{v:.3f}" for v in vals) + " |")
    lines += [
        "",
        "## 合成样例中的接管与显示",
        "",
        "| 组合 | 窗外未计入的高位 MiB | 低位接管 MiB | 低位拒绝 MiB | 低位报表增量 MiB | XNU 管理合计 MiB | 后续空闲 MiB |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for key, row in data["cases"].items():
        extra = row["outside_accounting"]
        vals = [
            row["outside_above"],
            extra["adopted_bytes"],
            extra["refused_bytes"],
            extra["reported_increment_bytes"],
            row["record_managed_bytes"],
            row["record_free_bytes"],
        ]
        lines.append("| " + key + " | " + " | ".join(f"{v/w.M:.3f}" for v in vals) + " |")
    lines += [
        "",
        "特意在自动窗口样例中让报表增量小于已接管量，防止把显示、接管与当时空闲三者混同。",
    ]
    return "\n".join(
        lines + ["", "[对账规则](../../docs/boot-session.md) · [结构化明细](summary.json)", ""]
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--capture", type=Path)
    ap.add_argument("--record-sha256")
    ap.add_argument("--view-sha256")
    ap.add_argument("--require-device", action="store_true")
    a = ap.parse_args()
    if a.capture or a.record_sha256 or a.view_sha256:
        doc = capture(a.capture, a.record_sha256, a.view_sha256)
        print(r.encode(doc))
        return 2 if doc["status"] == "blocked" or a.require_device else 0
    r.publish(OUT, "summary", blocked(ValueError("E_INCOMPLETE")), "# 检查未通过\n")
    result = demo()
    r.publish(OUT, "summary", result, render(result))
    print(len(result["cases"]), "synthetic sessions. bootable=false")
    return 2 if a.require_device else 0


if __name__ == "__main__":
    raise SystemExit(main())
