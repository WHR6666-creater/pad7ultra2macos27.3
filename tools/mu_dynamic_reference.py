"""Reconcile locked third-party O80 *summaries*, never a live memory map."""
import json
import re
import tomllib

if __package__:
    from . import mu_dynamic as sim
else:
    import mu_dynamic as sim
from tools import jinghu_memory as m

SLUG = "yanghoalin/UniXNU-jinghu"
COMMIT = "8fd49e15ecb4f781c9b8ce299a19310d1e54d314"
REVIEW = {
    "fixtures/o80.json": "7ee217947bdd5fc59d685e48bdd282674f1dbe3764a468e6defec477a69dc674",
    "docs/inspection.md": "74810acebf5f18349d196f1deaf9ce70655bfa8904119ca4d4f52c0d5efc4b6d",
    "target.toml": "bb773f5c0e3eea1b0e30eb30b1b7af3e03f0eb60c45a5d92435e62b63920c276",
    "board.toml": "fe2393ac944c139df7c07d65c32e547bacc3fceff4ab5b8834cbdea42fd938e4",
    "tools/ram.py": "99a291d7958b3ab90eef34299c318463e30e30528d62a327dc43c43cb1876238",
}


def scope(p, stock, old):
    """Compare physical intervals, not node aliases or unit address suffixes."""
    active = [r for r in old["nodes"] if not r["disabled"]]
    old_fixed = [m.interval(r) for r in active if "start" in r]
    fixed = [tuple(row) for seq in stock["fixed_reserved"].values() for row in seq]
    dynamic = {r["name"]: dict(allowed=r["allocation_window"], bytes=r["size"],
                               alignment=r["alignment"]) for r in active if "size" in r}
    m.need(len(old_fixed) == len(fixed) == 26 and len(dynamic) == 10 and
           dynamic == stock["dynamic_limits"] and set(dynamic) == set(stock["dynamic_reserved"]),
           "E_PUBLIC_SHAPE")
    m.need(not m.intersect(fixed, p["ceiling"]), "E_PUBLIC_FIXED_OVERLAP")
    old_only = m.subtract(old_fixed, fixed)
    new_only = m.subtract(fixed, old_fixed)
    display = m.interval(next(r for r in old["descriptor_table"] if r["name"] == "Display Reserved"))
    display_old = m.intersect(old_only, [display])
    display_new = m.intersect(new_only, [display])
    xhee = m.subtract(old_only, [display])
    m.need(m.total(display_old) == m.total(display_new) == 66*sim.M and
           not m.subtract(new_only, [display]) and m.total(xhee) == 24*sim.M and
           not m.subtract(xhee, [p["banks"][0]]), "E_PUBLIC_DIFF")
    # Negative control only. No candidate is built from the omitted areas.
    gaps = [m.interval(r) for r in old["bank0_unclassified"]]
    heap = m.interval(next(r for r in old["descriptor_table"] if r["name"] == "DXE Heap"))
    m.need(not m.intersect(xhee, gaps+fixed+p["ceiling"]), "E_DUPLICATE_GAP")
    negative = {}
    for page in m.PAGES:
        total = m.total(m.align([*p["ceiling"], *gaps, *xhee, heap], page))
        negative[str(page)] = dict(bytes=total, deficit_bytes=m.deficit(total),
                                   authorized_increment_bytes=0)
    return dict(identical_fixed_intervals=len(set(old_fixed) & set(fixed)),
                total_fixed_intervals=len(fixed), dynamic_records_matching=len(dynamic),
                display_old_only=m.encoded(display_old), display_new_only=m.encoded(display_new),
                xhee_old_only=m.encoded(xhee), ceiling_overlap_bytes=0, authorized_increment_bytes=0,
                counterfactual_all_gaps_heap_xhee_no_bank2=negative), fixed, dynamic


def reconcile(p, dll, locked, oracle, validate):
    src = locked(SLUG, COMMIT, REVIEW)
    target = tomllib.loads(src["target.toml"])
    board = tomllib.loads(src["board.toml"])
    stock = json.loads(src["fixtures/o80.json"])
    docs = src["docs/inspection.md"]
    android = target["observed"]["memtotal_kib"]
    m.need(f"{android:,} KiB" in docs and not target["verification"]["live_memory_map_checked"]
           and target["firmware"]["build"] == stock["build"] and target["device"]["ram_gib"] == 12
           and target["device"]["storage_gb"] == 512, "E_PUBLIC_IDENTITY")
    start = int(re.search(r"设备树的\s*.(0x[\da-fA-F]+).", docs)[1], 16)
    size = int(board["payload"]["dram_size"], 16)
    owned = int(board["payload"]["adt"]["owned_memory_size"], 16)
    span = [(start, start+size)]
    m.need(size == 3584*sim.M and owned == 3*sim.G and not m.subtract(span, p["ceiling"]),
           "E_PUBLIC_WINDOW")
    # Re-extract the old declarations from their locked sources, check the report.
    from tools import source_memory
    base_locks = json.loads((sim.ROOT/"repo-lock.json").read_text("utf8"))
    rerun = source_memory.re_extract(base_locks)
    mi = next(row for row in base_locks if row["slug"] == source_memory.MI)
    basic = "xring-dts/O1/soc/O1_basic.dts"
    overlay = source_memory.O80+"o80_pad_memory.dtsi"
    dts = source_memory.source(mi, basic)
    pad = source_memory.source(mi, overlay)
    body = re.search(r"franklin1_memory:\s*memory@0\s*\{(.*?)\};", dts, re.S)[1]
    words = re.search(r"\breg\s*=\s*<([^>]+)>", body)[1].split()
    m.need(len(words) == 12 and re.search(r"&\{/\}\s*\{\s*\};", pad) and "memory@" not in pad,
           "E_STOCK_MEMORY")
    cells = [int(w, 16) for w in words]
    m.need(all(0 <= c < 1 << 32 for c in cells), "E_STOCK_CELLS")
    pairs = [(h << 32)+l for h, l in zip(cells[::2], cells[1::2])]
    ranges = [(a, a+size) for a, size in zip(pairs[::2], pairs[1::2])]
    m.need(ranges == list(map(tuple, stock["banks"])) and ranges[2] == p["banks"][2]
           and m.total(ranges) == 8*sim.G, "E_STOCK_MAP_MISMATCH")
    mi_map = dict(slug=mi["slug"], sha=mi["resolved_sha"], files={f: mi["files"][f] for f in (basic, overlay)},
                  banks=m.encoded(ranges), static_bytes=m.total(ranges), high_bank_matches=True,
                  o80_memory_overlay_empty=True, ranges_match_public_summary=True)
    old = json.loads((sim.ROOT/"reports/memory/source-delta.json").read_text("utf8"))
    for key in ("nodes", "descriptor_table", "bank0_unclassified", "static_after_fixed_and_heap"):
        m.need(json.loads(json.dumps(rerun[key])) == old[key], "E_OLD_SOURCE_DRIFT")
    diffs, fixed, dynamic = scope(p, stock, old)
    risks = {k: v["bytes"] for k, v in dynamic.items() if m.intersect([v["allowed"]], span)}
    m.need(len(risks) == 6 and sum(risks.values()) == 656*sim.M and not m.intersect(span, fixed),
           "E_PUBLIC_RISK")
    case = next(r for r in sim.cases() if r["name"] == "public-window-cut")
    cut = int(re.search(r'yield "cuts-test-window", 8, (0x[\da-fA-F]+)', src["tools/ram.py"])[1], 16)
    expected = {"static-8": 8, "synthetic-12": 12, "cut-12": 12}
    results = {}
    for key, gib in expected.items():
        banks = tuple(map(tuple, stock["banks"])) if gib == 8 else p["banks"]
        # Synthetic geometry replay only. Dynamic requests are left unresolved,
        # so neither the tree nor the copied summary can grant any memory.
        data = sim.fixture(p, case if key == "cut-12" else {"name": key}, banks=banks, fixed=fixed,
                           unresolved=dynamic)
        shape, values = oracle(dll, p, data)
        cap, total, raw = values
        wire = sim.HANDOFF.pack(b"ODYNRAM1", *values)
        expected_cap = cut if key == "cut-12" else banks[1][1]-sim.GUARD
        m.need(total == gib*sim.G and cap == expected_cap, "E_PUBLIC_ORACLE")
        validate(dll, p, shape, wire, 16384, checks=3, expect=2)
        result = sim.evaluate(p, data, sim.observation(p, *data))
        m.need(result["status"] == "blocked" and result["handoff_candidate_bytes"] is None and
               result["reasons"] == (["E_12G_GEOMETRY"] if gib == 8 else ["dynamic_reservation"]),
               "E_PUBLIC_UNRESOLVED")
        if gib == 8:
            validate(dll, p, shape, wire, 16384, expect=3)

        results[key] = dict(total_ram_bytes=total, raw_bank1_bytes=raw, mu_end=hex(cap),
                            main_length_bytes=cap-p["main"], outside_sample_bytes=m.total(
                                m.subtract(span, [(p["main"], cap)])), unresolved_owners_blocked=True,
                            blocked_reasons=result["reasons"],
                            passed_target_geometry=(shape["banks"] == p["banks"]))
    m.need(results["cut-12"]["outside_sample_bytes"] == 128*sim.M, "E_PUBLIC_CUT")
    return dict(status="summary-comparison-only", slug=SLUG, sha=COMMIT, files=REVIEW,
                firmware=stock["build"], compatible=stock["compatible"], model=stock["model"],
                micode_static_reg=mi_map,
                existing_capture_identity_matches=(stock["compatible"] == "XiaoMi,Franklin1-o80-pad"
                                                   and stock["model"] == "XiaoMi Franklin1 O80 PAD"),
                reported_android_kib=android, reported_android_gib=android/(1 << 20),
                reported_android_page=target["observed"]["android_page_bytes"],
                source_os_profile=board["board"]["os_profile"], source_example=board["board"]["example"],
                device_verified=False, handoff_candidate_bytes=None, xnu_owned_bytes=None,
                runtime_free_bytes=None, samples=results, old_source_comparison=diffs,
                sample_window=m.encoded(span), sample_owned_bytes=owned,
                dynamic_requests_bytes=sum(r["bytes"] for r in dynamic.values()),
                touching_requests_bytes=sum(risks.values()), touching_requests=risks,
                authorization="none; summary only, no matching live FDT or EFI ownership")
