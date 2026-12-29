"""Passive UFS/SMMU subpage reconciliation. Never builds hardware descriptors or touches a device."""
from __future__ import annotations

import argparse
from hashlib import sha1
from pathlib import Path
import stat

if __package__:
    from . import ufs_handoff as uf
else:
    import ufs_handoff as uf

mu, rec, inp, xa, need, m = uf.mu, uf.rec, uf.inp, uf.xa, uf.need, uf.m
ROOT = mu.ROOT
OUT = ROOT/"reports/dma-coverage"
SCHEMA = "jinghu-ufs-subpage-v1"
CANDIDATE = "324387f44c2f580043a719cf342329ec154811bc"
KIT = "1ed0093b003d6f90cbd2f93f01f2c27cb4afeaec"
SLUG = "UniXNU/ArmSmmu4K"
PROFILE = "myendless1/UniXNU"
PIN = {
    "ArmSmmu4KLive.c": ("eff36106b78450415f8654f30bd794950df41dd9",
                        "535db88814deee36b38cf92a258a2e18f15d96c5bcffddaede046f67365a72fa"),
    "ArmSmmu4KLive.h": ("1171102905b33bc953f1d95018f07fb821710a8f",
                        "fe97ba73733d7442d7dd07a5c1a78423f730769bac0b31e2b9627c85b13bbbaa"),
}
SUB = 4096
WIDTHS = (32, 36, 40, 42, 44, 48)
SAFE = dict(**uf.SAFE, smmu_programmed=False, hardware_subpages=None,
            hardware_smmu_state=None, bank2_claimed_bytes=0, issued_mappings=0)
INVALID = (ValueError, TypeError, KeyError, IndexError, OSError, OverflowError, RecursionError, AttributeError)
canonical = mu.record_digest


def sources():
    """Verify only the already locked text and gitlink. Never imports or executes upstream code."""
    folder = ROOT/"reports/tip-20261229"
    for slug, commit in ((SLUG, KIT), (PROFILE, CANDIDATE)):
        lock = rec.parse_json(rec.read_bytes(folder/(slug.replace("/", "--")+".json")))
        need(lock["slug"] == slug and lock["resolved_sha"] == commit and
             lock["local_modifications"] is False and lock["compiled"] is False, "E_DMA_SOURCE_LOCK")
        path = ROOT/"refs"/slug/commit
        index = (path/".index").read_text("utf8").splitlines()
        if slug == PROFILE:
            need(f"160000 commit {KIT}\tkits/ArmSmmu4K" in index, "E_DMA_GITLINK")
            continue
        for leaf, (blob, sha) in PIN.items():
            raw = rec.read_bytes(path/leaf)
            need(sha1(b"blob %d\0" % len(raw)+raw).hexdigest() == blob == lock["git_blob_ids"][leaf]
                 and f"100644 blob {blob}\t{leaf}" in index
                 and rec.digest(raw) == sha == lock["files"][leaf], "E_DMA_SOURCE_DIGEST")
            if leaf.endswith(".c"):
                expected = " || ".join(f"bits=={w}" for w in WIDTHS)
                need(f"#define PAGE UINT64_C({SUB})" in raw.decode("utf8") and
                     expected in raw.decode("utf8"), "E_DMA_SOURCE_GEOMETRY")
    return dict(**SAFE, status="source-only", candidate=CANDIDATE, kit=KIT, subpage_bytes=SUB,
                pa_widths=list(WIDTHS), compiled=False,
                files={k: dict(blob=v[0], sha256=v[1]) for k, v in PIN.items()})


def positive(value, reason):
    return xa.number(value, reason, positive=True)


def size_end(start, size, limit, reason):
    xa.number(start, reason)
    positive(size, reason)
    need(start < limit and size <= limit-start, reason)
    return start+size


def binding(ctx, log, log_hash):
    # The scope of the sidecar is one UFS queue, medium, LUN and lease.
    return {"identity": ctx["identity"], "record_sha256": ctx["manifest_sha256"],
            "handoff_sha256": ctx["handoff_sha256"], "ufs_sha256": log_hash,
            "queue": {k: log["queue"][k] for k in ("epoch", "media", "lun", "mode", "qid")},
            "lease": {k: log["dma"][k] for k in ("bank", "translation", "address_bits", "page",
                                                   "lease_start", "lease_end", "lease_ns", "release_ns")}}


def profile(doc, norm):
    fields = ("scope_tag", "source", "region", "iova_bits", "physical_bits", "granule_bytes",
              "translation_observed")
    xa.fields(doc, fields, "E_DMA_PROFILE")
    need(doc["source"] == "detached-translation-observation" and doc["region"] == "lower"
         and xa.number(doc["granule_bytes"], "E_DMA_GRANULE") == SUB, "E_DMA_GRANULE")
    tag = inp.sha(doc["scope_tag"])
    s, pages = norm["session"], norm["pages"]
    ib = xa.number(doc["iova_bits"], "E_DMA_WIDTHS")
    pb = xa.number(doc["physical_bits"], "E_DMA_WIDTHS")
    need(32 <= ib <= 48 and pb in WIDTHS, "E_DMA_WIDTHS")
    expected = "identity" if s["translation"] == 1 else "translated"
    need(doc["translation_observed"] == expected, "E_DMA_PATH")
    bus_limit = min(1 << ib, 1 << s["address_bits"])
    pa_limit = 1 << pb
    pg = s["page"]
    need(pg in m.PAGES and s["lease_end"] <= pa_limit and
         pages[0][1]+(len(pages)+1)*pg <= bus_limit, "E_DMA_WIDTH")
    # A low-address projection obtained just by dropping the high bits is ambiguous.
    for physical, bus in pages:
        need(not any((1 << bits) <= physical and bus == physical % (1 << bits)
                     for bits in range(32, pb)), "E_DMA_TRUNCATION")
    return tag, pa_limit, bus_limit


def protection(entries, norm, pa_limit):
    """Byte-accurate extra exclusions, including the table storage and both full guard pages."""
    s = norm["session"]
    pg, lo, hi = s["page"], s["lease_start"], s["lease_end"]
    expected = {"guard-before": (lo, lo+pg), "guard-after": (hi-pg, hi)}
    need(type(entries) is list and len(entries) <= 4096, "E_DMA_PROTECTION")
    need(len(entries) >= 3, "E_DMA_PROTECTION_INCOMPLETE")
    previous = tables = 0
    for row in entries:
        xa.fields(row, ("kind", "start", "size"), "E_DMA_PROTECTION")
        kind = row["kind"]
        a = row["start"]
        b = size_end(a, row["size"], pa_limit, "E_DMA_PROTECTION")
        need(type(kind) is str and previous <= a, "E_DMA_PROTECTION")
        previous = b
        if kind in expected:
            need((a, b) == expected.pop(kind), "E_DMA_GUARD_SIZE")
        else:
            need(kind in ("table-storage", "reserved"), "E_DMA_PROTECTION")
            if kind == "table-storage":
                need(a % SUB == b % SUB == 0, "E_DMA_TABLE_ALIGNMENT")
                tables += 1
            # Even one byte in a descriptor, unused payload tail or guard compromises the lease.
            need(b <= lo or hi <= a, "E_DMA_PROTECTED_OVERLAP")
    need(not expected and tables > 0, "E_DMA_PROTECTION_INCOMPLETE")
    need(not m.intersect([(lo, hi)], norm["denied"]) and
         any(a <= lo < hi <= b for a, b in norm["eligible"]), "E_DMA_OWNERSHIP")


def snapshot(rows, norm, pa_limit, bus_limit):
    """Test every observed 4 KiB interval against its parent XNU page, including all guards."""
    s, pages = norm["session"], norm["pages"]
    pg = s["page"]
    per = pg//SUB
    n = len(pages)
    need(type(rows) is list and len(rows) == (n+2)*per, "E_DMA_PAGE_COUNT")
    address = pages[0][1]-pg
    physical, bus_addrs, attributes = set(), set(), {}
    for pos, row in enumerate(rows):
        xa.fields(row, ("page", "part", "physical", "bus", "bytes", "observed", "attribute_tag"), "E_DMA_ROW")
        parent, part = divmod(pos, per)
        need(xa.number(row["page"], "E_DMA_POSITION") == parent and
             xa.number(row["part"], "E_DMA_POSITION") == part, "E_DMA_POSITION")
        pa, bus = row["physical"], row["bus"]
        size_end(pa, row["bytes"], pa_limit, "E_DMA_PA_RANGE")
        size_end(bus, row["bytes"], bus_limit, "E_DMA_BUS_RANGE")
        need(row["bytes"] == SUB and pa % SUB == bus % SUB == 0, "E_DMA_SIZE")
        need(pa not in physical and bus not in bus_addrs, "E_DMA_ALIAS")
        physical.add(pa)
        bus_addrs.add(bus)
        if parent in (0, n+1):
            # Guard PA and neighbouring bus intervals are independent negative observations.
            need(row["observed"] == "guard-absent" and row["attribute_tag"] is None,
                 "E_DMA_GUARD_VISIBLE")
        else:
            want_pa, want_bus = pages[parent-1]
            need(row["observed"] == "covered", "E_DMA_HOLE")
            # Opaque equivalence labels only. No permissions, descriptors or cache settings.
            label = inp.sha(row["attribute_tag"])
            need(attributes.setdefault(parent, label) == label, "E_DMA_MIXED_ATTRIBUTES")
            need(pa == want_pa+part*SUB, "E_DMA_PA_MISMATCH")
            need(bus == want_bus+part*SUB, "E_DMA_IOVA_MISMATCH")
        need(pa == s["lease_start"]+pos*SUB and bus == address+pos*SUB, "E_DMA_ADJACENCY")
    return canonical(rows)


def observations(side, norm, tag, pa_limit, bus_limit):
    """Matching endpoints alone do not exclude a change followed by rollback."""
    stream, snaps = side["interval"], side["samples"]
    xa.fields(stream, ("source", "scope_tag", "first_ns", "last_ns", "generation", "changes",
                       "lost", "faults", "aliases", "continuous", "observed_events"), "E_DMA_INTERVAL")
    need(stream["source"] == "continuous-lease-observation" and stream["scope_tag"] == tag
         and stream["continuous"] is True, "E_DMA_INTERVAL")
    for key in ("changes", "lost", "faults", "aliases"):
        need(xa.number(stream[key], "E_DMA_UNCERTAIN") == 0, "E_DMA_UNCERTAIN")
    s, events = norm["session"], norm["events"]
    need(positive(stream["observed_events"], "E_DMA_MISSING_EVENT") == len(events), "E_DMA_MISSING_EVENT")
    generation = positive(stream["generation"], "E_DMA_GENERATION")
    a, b = (positive(stream[key], "E_DMA_TIME") for key in ("first_ns", "last_ns"))
    need(s["lease_ns"] < a < events[0]["prepared_ns"] and
         events[-1]["checked_ns"] < b < s["release_ns"], "E_DMA_TIME")
    need(type(snaps) is list and len(snaps) == 2, "E_DMA_SNAPSHOTS")
    signatures = []
    for snap, phase, t in zip(snaps, ("before", "after"), (a, b)):
        xa.fields(snap, ("phase", "scope_tag", "at_ns", "generation", "prepared", "poisoned",
                         "detached", "observations", "observations_sha256"), "E_DMA_SAMPLE")
        need(snap["phase"] == phase and snap["scope_tag"] == tag and
             positive(snap["at_ns"], "E_DMA_TIME") == t, "E_DMA_SAMPLE")
        need(positive(snap["generation"], "E_DMA_GENERATION") == generation, "E_DMA_GENERATION")
        need(snap["prepared"] is True and snap["poisoned"] is False and
             snap["detached"] is False, "E_DMA_UNCERTAIN")
        digest = snapshot(snap["observations"], norm, pa_limit, bus_limit)
        need(digest == snap["observations_sha256"], "E_DMA_SNAPSHOT_DIGEST")
        signatures.append(digest)
    need(signatures[0] == signatures[1], "E_DMA_CHANGED")
    return generation, signatures[0]


def ledger(rows, norm, log, tag, generation, signature):
    events, pages = norm["events"], norm["pages"]
    need(type(rows) is list and len(rows) == len(events), "E_DMA_MISSING_EVENT")
    touched = 0
    for item, e, raw in zip(rows, events, log["events"]):
        xa.fields(item, ("index", "event_sha256", "scope_tag", "request_token", "completion_token",
                         "first_ns", "last_ns", "generation_before", "generation_after",
                         "observations_sha256", "descriptor_bus", "payload_bus", "payload_bytes",
                         "payload_subpages", "guard_before_sha256", "guard_after_sha256"), "E_DMA_EVENT")
        need(item["scope_tag"] == tag and item["event_sha256"] == canonical(raw) and
             item["observations_sha256"] == signature, "E_DMA_EVENT_BINDING")
        for key in ("index", "request_token", "completion_token"):
            need(positive(item[key], "E_DMA_EVENT") == e[key], "E_DMA_EVENT")
        for key in ("generation_before", "generation_after"):
            need(positive(item[key], "E_DMA_GENERATION") == generation, "E_DMA_GENERATION")
        for key in ("guard_before_sha256", "guard_after_sha256"):
            need(item[key] == raw[key], "E_DMA_EVENT_GUARD")
        need(positive(item["first_ns"], "E_DMA_TIME") == e["prepared_ns"] and
             positive(item["last_ns"], "E_DMA_TIME") == e["checked_ns"], "E_DMA_TIME")
        span = positive(item["payload_bytes"], "E_DMA_PAYLOAD")
        first = positive(item["payload_bus"], "E_DMA_PAYLOAD")
        desc = positive(item["descriptor_bus"], "E_DMA_DESCRIPTOR")
        need(desc == pages[0][1], "E_DMA_DESCRIPTOR")
        need(first == e["data_bus"] == pages[1][1] and
             span == e["received_bytes"] == e["requested_bytes"] and
             first+span <= pages[-1][1]+norm["session"]["page"], "E_DMA_PAYLOAD")
        parts = (span+SUB-1)//SUB
        need(positive(item["payload_subpages"], "E_DMA_PAYLOAD") == parts, "E_DMA_PAYLOAD")
        touched += parts
    return touched


def compare(ctx, log, log_hash, side):
    positive(ctx["takeover"], "E_DMA_XNU")
    norm = uf.normalize(ctx, log)
    base = uf.compare(norm)
    xa.fields(side, ("schema", "source", "reference_candidate", "reference_kit", "binding", "profile",
                     "protected", "interval", "samples", "events"), "E_DMA_FIELDS")
    need(side["schema"] == SCHEMA and side["source"] == "detached-ufs-subpage-log" and
         side["reference_candidate"] == CANDIDATE and side["reference_kit"] == KIT, "E_DMA_SOURCE")
    xa.same(side["binding"], binding(ctx, log, log_hash), "E_DMA_BINDING")
    tag, pa_limit, bus_limit = profile(side["profile"], norm)
    protection(side["protected"], norm, pa_limit)
    generation, signature = observations(side, norm, tag, pa_limit, bus_limit)
    touched = ledger(side["events"], norm, log, tag, generation, signature)
    per = norm["session"]["page"]//SUB
    mapped = len(norm["pages"])*per
    need((mapped+2*per)*SUB == base["protected_bytes"], "E_DMA_CONSERVATION")
    return dict(xnu_page_bytes=per*SUB, smmu_subpage_bytes=SUB, subpages_per_page=per,
                xnu_buffer_pages=len(norm["pages"]), covered_subpages=mapped,
                descriptor_subpages=per, payload_subpages=mapped-per, absent_guard_subpages=2*per,
                lease_bytes=base["protected_bytes"], samples=2, events=len(norm["events"]),
                event_payload_subpage_visits=touched, log_read_bytes=base["read_bytes"])


def blocked(exc):
    return dict(**SAFE, status="blocked", reasons=uf.handoff.refusal(exc)["reasons"])


def evaluate(raw, blobs, anchor, log_raw, log_hash, side_raw, side_hash, *, kind):
    try:
        for data, digest, why in ((log_raw, log_hash, "E_UFS_LOG_DIGEST"),
                                  (side_raw, side_hash, "E_DMA_LOG_DIGEST")):
            need(type(data) is bytes and 0 < len(data) <= rec.MAX_BYTES and
                 rec.digest(data) == inp.sha(digest), why)
        # Always require complete XNU ownership and later free-count records. No fallback.
        ctx = uf.context(raw, blobs, anchor, kind=kind, handoff_only=False)
        if kind == "capture":
            sources()
        counts = compare(ctx, rec.parse_json(log_raw), log_hash, rec.parse_json(side_raw))
        return dict(**SAFE, kind=kind, status="synthetic-only" if kind == "synthetic" else "record-consistent",
                    detached_only=True, manual_review_required=True, counts=counts, reasons=[])
    except INVALID as exc:
        return blocked(exc)


def capture(directory, anchor, log_hash, side_hash):
    try:
        inp.sha(log_hash)
        inp.sha(side_hash)
        raw, blobs = inp.files(directory, anchor, False)
        root = inp._local_root(directory)
        def read(name):
            path = root/name
            info = path.lstat()
            need(stat.S_ISREG(info.st_mode) and not getattr(
                info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT, "E_DMA_FILE")
            return rec.read_bytes(path)
        return evaluate(raw, blobs, anchor, read("ufs-log.json"), log_hash, read("smmu-coverage.json"),
                        side_hash, kind="capture")
    except INVALID as exc:
        return blocked(exc)


def synthetic(**kwargs):
    """Construct fictitious observations in memory only. No device format or descriptor is produced."""
    if __package__:
        from . import ufs_handoff_demo as examples
    else:
        import ufs_handoff_demo as examples
    packet = examples.bundle(**kwargs)
    raw, blobs, anchor, data, digest = packet
    ctx = uf.context(raw, blobs, anchor, kind="synthetic")
    log = rec.parse_json(data)
    dma = log["dma"]
    pg, lo, hi = dma["page"], dma["lease_start"], dma["lease_end"]
    per = pg//SUB
    pages = dma["pages"]
    tag = rec.digest(b"detached-demo-scope")
    start, finish = dma["lease_ns"]+1, dma["release_ns"]-1
    profile_doc = dict(scope_tag=tag, source="detached-translation-observation", region="lower",
                       iova_bits=36 if dma["address_bits"] == 64 else 32,
                       physical_bits=36, granule_bytes=SUB,
                       translation_observed="identity" if dma["translation"] == "direct" else "translated")
    protected = [dict(kind="table-storage", start=lo-pg, size=SUB),
                 dict(kind="guard-before", start=lo, size=pg),
                 dict(kind="guard-after", start=hi-pg, size=pg)]
    interval = dict(source="continuous-lease-observation", scope_tag=tag, first_ns=start, last_ns=finish,
                    generation=11, changes=0, lost=0, faults=0, aliases=0, continuous=True,
                    observed_events=len(log["events"]))
    snapshots = []
    for phase, time in (("before", start), ("after", finish)):
        observed = []
        for page in range(len(pages)+2):
            guard = page == 0 or page > len(pages)
            for j in range(per):
                offset = page*pg+j*SUB
                observed.append(dict(page=page, part=j, physical=lo+offset,
                                     bus=pages[0]["bus"]-pg+offset, bytes=SUB,
                                     observed="guard-absent" if guard else "covered",
                                     attribute_tag=None if guard else rec.digest(
                                         b"synthetic-command-attributes" if page == 1
                                         else b"synthetic-payload-attributes")))
        signature = canonical(observed)
        snapshots.append(dict(phase=phase, scope_tag=tag, at_ns=time, generation=11, prepared=True,
                              poisoned=False, detached=False, observations=observed,
                              observations_sha256=signature))
    journal = []
    for e in log["events"]:
        journal.append(dict(index=e["index"], event_sha256=canonical(e), scope_tag=tag,
                            request_token=e["request_token"], completion_token=e["completion_token"],
                            first_ns=e["prepared_ns"], last_ns=e["checked_ns"],
                            generation_before=11, generation_after=11,
                            observations_sha256=signature, descriptor_bus=pages[0]["bus"],
                            payload_bus=e["data_bus"], payload_bytes=e["requested_bytes"],
                            payload_subpages=max(1, e["blocks"]), guard_before_sha256=e["guard_before_sha256"],
                            guard_after_sha256=e["guard_after_sha256"]))
    doc = dict(schema=SCHEMA, source="detached-ufs-subpage-log", reference_candidate=CANDIDATE,
               reference_kit=KIT, binding=binding(ctx, log, digest), profile=profile_doc,
               protected=protected, interval=interval, samples=snapshots, events=journal)
    return packet, doc


def replay(packet, doc):
    raw = rec.encode(doc).encode("utf8")
    return evaluate(*packet, raw, rec.digest(raw), kind="synthetic")


def report():
    checks = {}
    for page in m.PAGES:
        for bank in ("Bank0", "Bank1"):
            for mode in ("legacy", "mcq"):
                for tr in ("direct", "translated"):
                    result = replay(*synthetic(page=page, bank=bank, mode=mode,
                                               translation=tr, early=mode == "mcq"))
                    need(result["status"] == "synthetic-only", "E_DMA_DEMO")
                    checks[f"{page}-{bank}-{mode}-{tr}"] = result["counts"]
    return dict(**SAFE, status="synthetic-only", candidate=CANDIDATE, kit=KIT,
                example_count=len(checks), checks=checks, detached_only=True,
                missing_subpage_controls=missing_controls())


def missing_controls():
    """Delete every one of the observed intervals in turn, both snapshots, both page sizes."""
    from copy import deepcopy
    count = 0
    for page in m.PAGES:
        packet, original = synthetic(page=page, mode="mcq")
        for i, snap in enumerate(original["samples"]):
            for j in range(len(snap["observations"])):
                side = deepcopy(original)
                target = side["samples"][i]
                del target["observations"][j]
                target["observations_sha256"] = canonical(target["observations"])
                out = replay(packet, side)
                need(out["status"] == "blocked" and out["reasons"] == ["E_DMA_PAGE_COUNT"] and
                     "counts" not in out, "E_DMA_NEGATIVE_CONTROL")
                count += 1
    return count


def template():
    """Show field shapes only. No usable addresses, subpage records, commands or identity."""
    _, sample = synthetic()
    def blank(value):
        if type(value) is dict:
            return {k: blank(v) for k, v in value.items()}
        if type(value) is list:
            return [blank(value[0])]
        return None
    result = blank(sample)
    for key in ("schema", "source", "reference_candidate", "reference_kit"):
        result[key] = sample[key]
    return result


def render(data):
    lines = ["# O80 UFS 子页核算", "",
             "只处理已有脱敏数值或自造样例。无设备访问、命令、页表写入或授权。实机结果均为空。", ""]
    if data["status"] == "source-only":
        lines += ["已复核候选分支与 ArmSmmu4K 的提交关联，核对两份原始文本的 Git blob 和 SHA-256。"
                  "仅据此确定本地数值检查口径，未编译或调用上游接口。", "",
                  "| 源码 | Git blob | SHA-256 |", "| --- | --- | --- |"]
        for name, item in data["files"].items():
            lines.append(f"| [{name}](https://github.com/{SLUG}/blob/{KIT}/{name}) "
                         f"| {item['blob']} | {item['sha256']} |")
    elif data["status"] == "synthetic-only":
        lines += [f"合成会话 {data['example_count']} 组。另对两种页长的两份快照逐项移除子页，"
                  f"{data['missing_subpage_controls']} 项均被拒绝，未留下部分计数。", "",
                  "| 场景 | XNU 缓冲页 | 已覆盖 4 KiB 子页 | 未映射保护子页 | 含保护区的总字节 |",
                  "| --- | ---: | ---: | ---: | ---: |"]
        for key, item in data["checks"].items():
            lines.append(f"| {key} | {item['xnu_buffer_pages']} | {item['covered_subpages']} | "
                         f"{item['absent_guard_subpages']} | {item['lease_bytes']:,} |")
        lines += ["", "每组含一条容量记录和三条完成记录。逻辑读取长度 151,552 B 是日志样本值。"
                  "载荷子页跨事件累计出现 38 次，其中容量响应一次。计数不代表传输成功或实机能力。"]
    else:
        lines.append("输入或来源校验未通过，本轮无可采信计数。")
    return "\n".join([*lines, "", "[离线核对说明](../../docs/dma-coverage.md)", ""])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--demo", action="store_true")
    group.add_argument("--check-sources", action="store_true")
    group.add_argument("--template", action="store_true")
    group.add_argument("--capture", type=Path)
    parser.add_argument("--manifest-sha256")
    parser.add_argument("--log-sha256")
    parser.add_argument("--coverage-sha256")
    args = parser.parse_args(argv)
    digests = args.manifest_sha256, args.log_sha256, args.coverage_sha256
    if args.capture is not None:
        print(rec.encode(capture(args.capture, *digests)), end="")
        return 2  # Even a consistent capture requires independent review.
    if any(item is not None for item in digests):
        parser.error("Digests require --capture.")
    if args.template:
        print(rec.encode(template()), end="")
        return 0
    name = "demo" if args.demo else "sources"
    pending = blocked(ValueError("E_DMA_INCOMPLETE"))
    rec.publish(OUT, name, pending, render(pending))
    try:
        data = report() if args.demo else sources()
    except INVALID as exc:
        data = blocked(exc)
    rec.publish(OUT, name, data, render(data))
    print(name, data["status"], data.get("example_count", ""), data.get("reasons", []))
    return 2 if data["status"] == "blocked" else 0


if __name__ == "__main__":
    raise SystemExit(main())
