"""Detached x0, standard-copy and plain initrd extent checks. No firmware HOB or image bytes."""
from __future__ import annotations

import argparse
from hashlib import sha1
import struct

if __package__:
    from . import handoff_record as hr, handoff_record_demo as examples
else:
    import handoff_record as hr
    import handoff_record_demo as examples

inp, xa, mu, m, rec = hr.inp, hr.xa, hr.mu, hr.m, hr.records
fdt, need, ROOT = mu.fdt, m.need, mu.ROOT
OUT = ROOT/"reports/hob-review"
UNI = "71222d64edd2abc26488368adf49898a08c5b0ed"
UNIT = "package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.c"
SCHEMA = "jinghu-detached-x0-v1"
SAFE = dict(device_verified=False, actual_entry_hob=None, actual_initrd_bytes=None,
            actual_base_tree=None, actual_table_installed=None, actual_ramdisk_published=None,
            bootable=False, media_accessed=False, hob_emitted=False, authorized_increment_bytes=0)
LIMIT, PAGE, MAX = 2*mu.M, 4096, m.MAX
KEYS = ("epoch origin_epoch hob_epoch table_epoch copy_epoch live_epoch owner_epoch "
        "origin_start origin_size handoff_x0 entry_x0 copy_start copy_size table_copy live_copy "
        "owner_start owner_size observed_start observed_end prepi_ns table_ns lookup_ns final_ns "
        "entry_count entry_value_bytes table_count fresh_origin chosen_plain mailbox_excluded "
        "padding_bytes padding_confirmed").split()
START, END = "linux,initrd-start", "linux,initrd-end"
INVALID = (ValueError, KeyError, OSError, RecursionError, OverflowError, TypeError, AttributeError, IndexError)


def sources():
    rows = {}
    for slug, revision, hashes in (
        ("ayyy7128/Mu-XringO1", mu.MU, {k: inp.MATERIAL[k] for k in (inp.DXE, inp.HEADER)}),
        ("UniXNU/UniXNU", UNI, {UNIT: "22398430f7fc3509dc04f2c30b86249de54868158498980590428f5965fbb919"}),
    ):
        name = slug.replace("/", "--")+"--"+revision[:12]+".json"
        lock = rec.parse_json(rec.read_bytes(ROOT/"reports/refresh-20261229"/name))
        need(lock["slug"] == slug and lock["resolved_sha"] == revision, "E_HOB_SOURCE")
        base = ROOT/"refs"/slug/revision
        index = (base/".index").read_text("utf8").splitlines()
        for path, expected in hashes.items():
            data = rec.read_bytes(base/path)
            blob = sha1(b"blob %d\0" % len(data)+data).hexdigest()
            need(rec.digest(data) == expected == lock["files"][path] and blob == lock["blob_ids"][path] and
                 f"100644 blob {blob}\t{path}" in index, "E_HOB_TEXT")
            if path == inp.DXE:
                need(b"InstallConfigurationTable (&gFdtTableGuid" in data and
                     b"BuildGuid" not in data and b"SIZE_2MB" in data, "E_HOB_DXE")
            if path == UNIT:
                need(b"GetFirstGuidHob (&mEntryArgHobGuid)" in data and
                     b"#define RAM_BLOCK_SIZE  512" in data and b"gFdtTableGuid" not in data, "E_HOB_CONSUMER")
            rows[path] = dict(slug=slug, revision=revision, sha256=expected, blob=blob)
    return dict(**SAFE, status="source-only", files=rows, compiled_upstream=False,
                provider="standard-configuration-table", consumer="entry-argument-hob")


def cells(data):
    need(type(data) is bytes and 40 <= len(data) <= LIMIT, "E_HOB_LENGTH")
    nodes, _ = fdt.parse_dtb(data)
    need([n.path for n in nodes.values() if n.name == "chosen"] == ["/chosen"], "E_HOB_CHOSEN")
    need(not any(node.path != "/chosen" and (START in node.props or END in node.props)
                 for node in nodes.values()), "E_HOB_PATH")
    width = nodes["/"].cells("#address-cells")
    props = nodes["/chosen"].props
    return fdt.be(props.get(START), width), fdt.be(props.get(END), width)


def review(case):
    """Original EntryArg HOB route. A standard table alone is never a substitute."""
    return _review_buffers(case, requires_entry=True)


def _review_buffers(case, *, requires_entry):
    """The independent table path additionally requires three descriptor observations."""
    xa.fields(case, ("evidence", "origin", "copy", "live", "denied"), "E_HOB_FIELDS")
    e = case["evidence"]
    xa.fields(e, KEYS, "E_HOB_OBSERVATIONS")
    for value in e.values():
        xa.number(value, "E_HOB_UINT")
    need(e["epoch"] and all(e[k] == e["epoch"] for k in KEYS[1:7]), "E_HOB_ROUND")
    if requires_entry:
        need(e["entry_count"] == 1 and e["entry_value_bytes"] == 8, "E_HOB_ENTRY")
    else:
        need(e["entry_count"] == e["entry_value_bytes"] == e["entry_x0"] == 0, "E_TABLE_CONFLICT")
        need(e["table_ns"] < e["lookup_ns"], "E_TABLE_LOOKUP")
    need(e["table_count"] == 1 and e["fresh_origin"] == 1, "E_HOB_SOURCE")
    need(e["chosen_plain"] == e["mailbox_excluded"] == 1, "E_HOB_ALTERNATE")
    need(0 < e["prepi_ns"] < e["table_ns"] < e["final_ns"] and
         e["prepi_ns"] < e["lookup_ns"] < e["final_ns"], "E_HOB_ORDER")
    original = case["origin"]
    need(all(type(case[k]) is bytes and 40 <= len(case[k]) <= LIMIT and
             case[k] == original for k in ("origin", "copy", "live")), "E_HOB_FDT_COPY")
    lo, hi = cells(original)
    n = len(original)
    a, b = fdt.extent(e["origin_start"], e["origin_size"], "E_HOB_ORIGIN")
    need(mu.M <= a < b <= 4*mu.G and a % 8 == 0 and a == e["handoff_x0"]
         and (not requires_entry or a == e["entry_x0"])
         and b-a >= n, "E_HOB_ORIGIN")
    c, d = fdt.extent(e["copy_start"], e["copy_size"], "E_HOB_COPY")
    need(c and c % PAGE == 0 and c == e["table_copy"] == e["live_copy"] and
         d-c == ((n+PAGE-1)//PAGE)*PAGE and (d <= a or b <= c), "E_HOB_COPY")
    need(0 < lo < hi and lo == e["observed_start"] and hi == e["observed_end"], "E_HOB_INITRD")
    # Round the length, not the absolute end. Do not infer coverage from a nearby page boundary.
    blocks = (hi-lo+511)//512
    rounded = blocks*512
    padding = rounded-(hi-lo)
    need(lo+rounded <= MAX and e["padding_bytes"] == padding and
         e["padding_confirmed"] == int(padding > 0), "E_HOB_PADDING")
    reservation = fdt.extent(e["owner_start"], e["owner_size"], "E_HOB_OWNER")
    need(0 < reservation[0] <= lo < lo+rounded <= reservation[1] and
         not m.intersect([reservation], [(a, b), (c, d)]), "E_HOB_OWNER")
    denied = case["denied"]
    need(type(denied) is list and 0 < len(denied) <= 8192, "E_HOB_DENIED")
    last = 0
    for begin, size in denied:
        left, right = fdt.extent(xa.number(begin, "E_HOB_RANGE"), xa.number(size, "E_HOB_RANGE"),
                                 "E_HOB_RANGE")
        need(last <= left and (right <= reservation[0] or reservation[1] <= left), "E_HOB_DENIED")
        last = right
    return dict(fdt_bytes=n, source_bytes=hi-lo, rounded_bytes=rounded, padding_bytes=padding,
                sector_count=blocks, last_sector=blocks-1)


def minimal(length=513, width=2, *, offset=0, start=None):
    """A tiny synthetic tree and scalar evidence only. No payload buffer and no firmware record."""
    first = 16*mu.M+offset if start is None else start
    end = first+length
    integer = mu.u64 if width == 2 else mu.u32
    props = {"/": {"#address-cells": mu.u32(width), "jinghu,synthetic": b""},
             "/chosen": {START: integer(first), END: integer(end)}}
    tree = mu.build_dtb(props, [])
    pad = (-length) % 512
    e = dict.fromkeys(KEYS[:7], 37)
    e.update(origin_start=3*mu.M, origin_size=PAGE, handoff_x0=3*mu.M, entry_x0=3*mu.M,
             copy_start=8*mu.M, copy_size=PAGE, table_copy=8*mu.M, live_copy=8*mu.M,
             owner_start=first, owner_size=min(MAX-first, length+pad), observed_start=first, observed_end=end,
             prepi_ns=100, table_ns=200, lookup_ns=250, final_ns=300, entry_count=1, entry_value_bytes=8,
             table_count=1, fresh_origin=1, chosen_plain=1, mailbox_excluded=1,
             padding_bytes=pad, padding_confirmed=int(bool(pad)))
    return dict(evidence=e, origin=tree, copy=memoryview(tree).tobytes(), live=memoryview(tree).tobytes(),
                denied=[(0, mu.M), (24*mu.M, mu.M)])


ROLES = {
    "origin": ("observed-private-x0", ("handoff_x0", "original_start", "held_bytes", "fresh")),
    "entry": ("observed-entry-argument", ("entry_arg_guid_matches", "value_bytes", "x0", "lookup_ns")),
    "copy": ("observed-dxe-copy", ("copy_start", "allocated_bytes")),
    "table": ("observed-standard-fdt-table", ("fdt_guid_matches", "copy_start")),
    "chosen": ("observed-plain-chosen", ("start", "end", "reserved_start", "reserved_bytes",
                                         "alternate_path", "padding_bytes", "padding_evidence")),
}


def normalize(raw, blobs, expected, origin, copied, observation, observation_sha256, *, kind):
    """Bind independent metadata to a complete existing receipt. Accept no HOB wire data or initrd."""
    need(type(observation) is bytes and 0 < len(observation) <= 65536 and
         rec.digest(observation) == inp.sha(observation_sha256), "E_HOB_DIGEST")
    side = rec.parse_json(observation)
    xa.fields(side, ("schema", "identity", "record_sha256", "handoff_sha256", *ROLES), "E_HOB_FIELDS")
    need(side["schema"] == SCHEMA and side["record_sha256"] == expected, "E_HOB_LINK")
    need(hr.evaluate(raw, blobs, expected, kind=kind)["status"] ==
         ("synthetic-only" if kind == "synthetic" else "record-consistent"), "E_HOB_RECEIPT")
    if kind == "capture":
        sources()
    identity, hashes = inp.manifest(raw, blobs, expected, kind, False)
    xa.same(side["identity"], identity, "E_HOB_ID")
    need(side["handoff_sha256"] == inp.chain(identity, hashes), "E_HOB_HANDOFF")
    live = blobs["live.dtb"]
    need(type(origin) is bytes and type(copied) is bytes and
         40 <= len(origin) == len(copied) == len(live) <= LIMIT and origin == copied == live,
         "E_HOB_FDT_COPY")
    tag = mu.record_digest(identity)
    for field, (role, keys) in ROLES.items():
        row = side[field]
        xa.fields(row, ("source", "identity_sha256", "fdt_sha256", *keys), "E_HOB_ROLE_FIELDS")
        need(row["source"] == role and row["identity_sha256"] == tag and
             row["fdt_sha256"] == hashes["live.dtb"], "E_HOB_ROLE_BINDING")
    src, hob, copy, table, init = (side[k] for k in ROLES)
    need(src["fresh"] is True and init["alternate_path"] == "mailbox-not-selected"
         and init["padding_evidence"] in ("none-required", "observed-safe-tail"), "E_HOB_ALTERNATE")
    trace = rec.parse_json(blobs["trace.json"])
    meta = rec.parse_json(blobs["snapshot.json"])
    values, final_ns = inp.provenance(identity, hashes, trace, meta, False)
    need(trace["dxe"]["copy_start"] == copy["copy_start"] and
         meta["dtb"]["start"] == table["copy_start"], "E_HOB_DXE")
    slots, _ = hr.memory.candidates(identity, blobs, values)
    # The full receipt has already bound every live owner to this capture.
    observed = (init["start"], init["end"])
    need(observed == cells(live), "E_HOB_INITRD")
    owner = fdt.extent(xa.number(init["reserved_start"], "E_HOB_OWNER"),
                       xa.number(init["reserved_bytes"], "E_HOB_OWNER"), "E_HOB_OWNER")
    original = fdt.extent(xa.number(src["original_start"], "E_HOB_ORIGIN"),
                          xa.number(src["held_bytes"], "E_HOB_ORIGIN"), "E_HOB_ORIGIN")
    copied_span = fdt.extent(xa.number(copy["copy_start"], "E_HOB_COPY"),
                             xa.number(copy["allocated_bytes"], "E_HOB_COPY"), "E_HOB_COPY")
    need([m.interval(v) for v in meta["live"] if v["owner"] == "initrd"] == [owner] and
         original in [m.interval(v) for v in meta["live"] if v["owner"] == "loader"],
         "E_HOB_LIVE_OWNER")
    need(any(a <= copied_span[0] < copied_span[1] <= b and typ == 4 and not attr & (1 << 63)
             for a, b, typ, attr, _ in fdt.efi_ranges(blobs["efi.bin"], meta["efi"])), "E_HOB_COPY_STORAGE")
    need(not m.intersect([owner, original, copied_span], slots["Bank0"]+slots["Bank1"]),
         "E_HOB_CANDIDATE")
    snap = fdt.to_snapshot(live, blobs["efi.bin"], meta)
    # Remove only this exact initrd's two self references from the conflict ledger.
    # Rebuild all other exclusions from the same detached tree and EFI observations.
    policy = mu.policy()
    free = m.intersect([m.interval(v) for v in snap["windows"]], policy["ceiling"])
    cut = m.subtract([(0, MAX)], free)
    cut.extend(m.interval(v) for v in rec.parse_json(blobs["xnu.json"])["ranges"])
    cut.extend([(values[0], policy["banks"][1][1]), policy["banks"][2]])
    owned = {("dt:/chosen", "initrd", observed), ("metadata:live", "initrd", owner)}
    for row in snap["exclude"]:
        span = m.interval(row)
        label = row["source"], row["reason"], span
        if label in owned:
            owned.remove(label)
        elif label != ("metadata:live", "loader", original):
            cut.append(span)
    need(not owned and not m.intersect([original], cut), "E_HOB_CONFLICT")
    cut.append(original)
    # The C ABI uses a compact nonzero round tag only after full SHA-256 matching above.
    # This tag is never used to authenticate the external receipt.
    e = dict.fromkeys(KEYS[:7], int(tag[:16], 16))
    e.update(origin_start=src["original_start"], origin_size=src["held_bytes"], handoff_x0=src["handoff_x0"],
             entry_x0=hob["x0"], copy_start=copy["copy_start"], copy_size=copy["allocated_bytes"],
             table_copy=table["copy_start"], live_copy=meta["dtb"]["start"],
             owner_start=init["reserved_start"], owner_size=init["reserved_bytes"],
             observed_start=init["start"], observed_end=init["end"],
             prepi_ns=trace["prepi"]["monotonic_ns"], table_ns=trace["dxe"]["monotonic_ns"],
             lookup_ns=hob["lookup_ns"], final_ns=final_ns, entry_count=hob["entry_arg_guid_matches"],
             entry_value_bytes=hob["value_bytes"], table_count=table["fdt_guid_matches"],
             fresh_origin=1, chosen_plain=1, mailbox_excluded=1, padding_bytes=init["padding_bytes"],
             padding_confirmed=int(init["padding_evidence"] == "observed-safe-tail"))
    return dict(evidence=e, origin=origin, copy=copied, live=live,
                denied=[(a, b-a) for a, b in m.merge(cut)])


def evaluate(*packet, kind):
    try:
        counts = review(normalize(*packet, kind=kind))
        return dict(**SAFE, status="synthetic-only" if kind == "synthetic" else "record-consistent",
                    counts=counts, manual_review_required=True, reasons=[])
    except INVALID as exc:
        return dict(**SAFE, status="blocked", reasons=hr.refusal(exc)["reasons"])


def synthetic(*, page=16384, early=False, bank="Bank1", aligned=False):
    """Synthetic tree, complete ownership chain and normalized observations. No real HOB or image."""
    need(bank in ("Bank0", "Bank1"), "E_HOB_BANK")
    raw, blobs, anchor = examples.bundle(page=page, early=early)
    identity, _ = inp.manifest(raw, blobs, anchor, "synthetic", False)
    meta, trace, xnu, free = (rec.parse_json(blobs[k+".json"]) for k in ("snapshot", "trace", "xnu", "free"))
    slots, _ = hr.memory.candidates(identity, blobs, mu.HANDOFF.unpack(blobs["odynram1.bin"])[1:])
    used = [m.interval(v) for v in xnu["ranges"]]
    origin = next(a for a, b in m.subtract(slots["Bank0"], used) if b-a >= 2*page)
    base = next(a for a, b in m.subtract(slots[bank], [*used, (origin, origin+page)]) if b-a >= 3*page)
    first = base+3
    length = page if aligned else page+19
    end = first+length
    nodes, reservations = fdt.parse_dtb(blobs["live.dtb"])
    props = {path: node.props for path, node in nodes.items()}
    props["/chosen"].update({START: mu.u64(first), END: mu.u64(end)})
    tree = mu.build_dtb(props, [(a, b-a) for a, b in reservations])
    need(len(tree) <= page, "E_HOB_SAMPLE_SIZE")
    blobs["live.dtb"] = tree
    tree_sha = rec.digest(tree)
    meta["dtb"]["sha256"] = trace["prepi"]["dtb_sha256"] = trace["dxe"]["dtb_sha256"] = tree_sha
    for start, size, owner in ((origin, page, "loader"), (base, 2*page, "initrd")):
        meta["live"].append(dict(meta["live"][0], owner=owner, start=start, size=size))
    blobs["snapshot.json"] = examples.serialize(meta)
    trace["snapshot_sha256"] = rec.digest(blobs["snapshot.json"])
    blobs["trace.json"] = examples.serialize(trace)
    hashes = {key: rec.digest(blobs[key]) for key in inp.BASE}
    xnu["handoff_sha256"] = inp.chain(identity, hashes)
    blobs["xnu.json"] = examples.serialize(xnu)
    hashes["xnu.json"] = free["xnu_sha256"] = rec.digest(blobs["xnu.json"])
    blobs["free.json"] = examples.serialize(free)
    hashes["free.json"] = rec.digest(blobs["free.json"])
    raw = examples.serialize(dict(schema=inp.VERSION, identity=identity, files=hashes))
    copy_start = meta["dtb"]["start"]
    side = dict(schema=SCHEMA, identity=identity, record_sha256=rec.digest(raw),
                handoff_sha256=xnu["handoff_sha256"])
    for field, (role, _) in ROLES.items():
        side[field] = dict(source=role, identity_sha256=mu.record_digest(identity), fdt_sha256=tree_sha)
    side["origin"].update(handoff_x0=origin, original_start=origin, held_bytes=page, fresh=True)
    side["entry"].update(entry_arg_guid_matches=1, value_bytes=8, x0=origin, lookup_ns=1500 if early else 2500)
    side["copy"].update(copy_start=copy_start, allocated_bytes=((len(tree)+PAGE-1)//PAGE)*PAGE)
    side["table"].update(fdt_guid_matches=1, copy_start=copy_start)
    side["chosen"].update(start=first, end=end, reserved_start=base, reserved_bytes=2*page,
                          alternate_path="mailbox-not-selected", padding_bytes=(-length) % 512,
                          padding_evidence="none-required" if aligned else "observed-safe-tail")
    data = examples.serialize(side)
    return raw, blobs, rec.digest(raw), memoryview(tree).tobytes(), memoryview(tree).tobytes(), data, rec.digest(data)


def variants():
    for page in m.PAGES:
        for early in (False, True):
            for bank in ("Bank0", "Bank1"):
                for aligned in (False, True):
                    name = f"{page}-{bank}-"+("early" if early else "late")+("-aligned" if aligned else "-tail")
                    yield name, synthetic(page=page, early=early, bank=bank, aligned=aligned)


def report():
    results = {}
    for name, packet in variants():
        data = evaluate(*packet, kind="synthetic")
        need(data["status"] == "synthetic-only", "E_HOB_SYNTHETIC")
        results[name] = data["counts"]
    unproven = []
    # Independently pin each incomplete observation to test its semantics, not a stale digest.
    for role, key, value in (("entry", "entry_arg_guid_matches", 0),
                             ("table", "fdt_guid_matches", 0),
                             ("chosen", "alternate_path", "unknown")):
        side = rec.parse_json(packet[-2])
        side[role][key] = value
        raw = examples.serialize(side)
        denied = evaluate(*packet[:-2], raw, rec.digest(raw), kind="synthetic")
        need(denied["status"] == "blocked" and "counts" not in denied, "E_HOB_CONTROL")
        unproven.extend(denied["reasons"])
    return dict(**SAFE, status="synthetic-only", examples=results, negative_controls=unproven)


def render(data):
    lines = ["# O80 的 FDT 来源和 initrd 边界", "",
             "仅核对来源和范围。没有读取系统镜像、生成 HOB、创建块设备或确认实际发布。"
             "实机底树、入口参数 HOB 和 initrd 状态均未知。", ""]
    if data["status"] == "source-only":
        lines += ["d205 的 O1FdtDxe 安装标准 FDT 配置表。71222d 的 UniXNURamDiskDxe 查找独立的入口参数 HOB。"
                  "已检查文本本身不能证明有其他组件创建了所需 HOB。", "",
                  "| 已锁公开文本 | Git blob | SHA-256 |", "| --- | --- | --- |"]
        for path, item in sorted(data["files"].items()):
            url = f"https://github.com/{item['slug']}/blob/{item['revision']}/{path}"
            lines.append(f"| [{path.split('/')[-1]}]({url}) | {item['blob']} | {item['sha256']} |")
    elif "examples" in data:
        lines += ["每组的来源、占用范围和时序均为人为设定的合成对照。"
                  "单有标准表、单有入口参数和无法排除替代来源的三个反例均已拒绝。", "",
                  "| 组合 | FDT 字节 | 有效长度 B | 额外尾部 B | 对齐长度 B | 逻辑扇区数 |",
                  "| --- | ---: | ---: | ---: | ---: | ---: |"]
        for key, item in sorted(data["examples"].items()):
            values = [item[k] for k in ("fdt_bytes", "source_bytes", "padding_bytes",
                                        "rounded_bytes", "sector_count")]
            lines.append("| "+key+" | "+" | ".join(f"{n:,}" for n in values)+" |")
    elif "comparisons" in data:
        counts = data["comparisons"]
        lines += [f"独立 MSVC 主机检查共 {counts['total_calls']:,} 次调用。"
                  f"接受 {counts['accepted']:,} 项，拒绝 {counts['rejected']:,} 项，"
                  f"另有 {counts['null_controls']} 个空参数对照。所有拒绝均检查非空输出清零。", "",
                  f"另将 {data['receipt_cases']} 组完整 d205、XNU 及所有权记录送入同一 C 核验器。"
                  "全部与独立 Python 计算一致。未编译或执行上游设备代码。"]
    else:
        lines.append("本轮检查未完成。")
    return "\n".join([*lines, "", "[只读核对说明](../../docs/hob-review.md)", ""])


def publish(name, make):
    pending = dict(**SAFE, status="blocked", reasons=["E_HOB_INCOMPLETE"])
    rec.publish(OUT, name, pending, render(pending))
    try:
        result = make()
    except INVALID as exc:
        result = dict(**SAFE, status="blocked", reasons=hr.refusal(exc)["reasons"])
    rec.publish(OUT, name, result, render(result))
    print(name, result["status"], result.get("comparisons", len(result.get("examples", {}))),
          result.get("reasons", []))
    return 2 if result["status"] == "blocked" else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--demo", action="store_true")
    group.add_argument("--check-sources", action="store_true")
    args = parser.parse_args(argv)
    return publish("demo", report) if args.demo else publish("sources", sources)


if __name__ == "__main__":
    raise SystemExit(main())
