"""Audit detached UFS observations against a revalidated d205 RAM receipt.

Never creates a command, reads a volume, discovers partitions or touches a bus.
Only fixed, local, redacted regular-file artifacts are accepted.
"""
from hashlib import sha1
from pathlib import Path
import argparse
import re
import stat
import struct
import sys

if __package__:
    from . import handoff_record as handoff
else:
    import handoff_record as handoff

inp, xa, rec, m, mu = handoff.inp, handoff.xa, handoff.records, handoff.m, handoff.mu
need = m.need
OUT = mu.ROOT/"reports/ufs-handoff"
SCHEMA = "jinghu-ufs-detached-v1"
BLOCK = 4096
SAFE = dict(device_verified=False, hardware_transport=False, media_accessed=False,
            issued_commands=0, dma_authorized=False, boot_authorized=False, storage_writes=0,
            hardware_capacity_bytes=None, hardware_read_bytes=None, physical_partition=None,
            hardware_queue_mode=None, xnu_owned_bytes=None, runtime_free_bytes=None)
MODE = {"legacy": 1, "mcq": 2}
TRANSLATION = {"direct": 1, "translated": 2}
OP = {"read-capacity-16": 1, "read-10": 2}


def uint(value, limit=m.MAX):
    need(type(value) is int and 0 <= value <= limit, "E_UFS_UINT")
    return value


def wire(value, length):
    need(type(value) is str and len(value) == 2*length and
         re.fullmatch("[0-9a-fA-F]+", value), "E_UFS_WIRE")
    return bytes.fromhex(value)


def context(raw, blobs, expected, *, kind, handoff_only=False):
    receipt = handoff.evaluate(raw, blobs, expected, kind=kind, handoff_only=handoff_only)
    need(receipt["status"] in ("synthetic-only", "record-consistent"), "E_UFS_HANDOFF")
    identity, hashes = inp.manifest(raw, blobs, expected, kind, handoff_only)
    trace = rec.parse_json(blobs["trace.json"])
    meta = rec.parse_json(blobs["snapshot.json"])
    values, stamp = inp.provenance(identity, hashes, trace, meta, handoff_only)
    slots, _ = handoff.memory.candidates(identity, blobs, values)
    # Reconstruct the excluded complement, never trust a log-supplied allowlist.
    banks = mu.policy()["banks"]
    rejected = m.subtract(banks, slots["Bank0"]+slots["Bank1"])
    takeover = 0
    if not handoff_only:
        xnu = rec.parse_json(blobs["xnu.json"])
        takeover = xnu["monotonic_ns"]
        rejected.extend(m.interval(row) for row in xnu["ranges"])
    return dict(identity=identity, manifest_sha256=expected, handoff_sha256=inp.chain(identity, hashes),
                slots=slots, denied=m.merge(rejected), stamp=stamp, takeover=takeover)


def normalize(ctx, log):
    """Check document identity and convert only explicitly present log values."""
    xa.fields(log, ("schema", "identity", "record_sha256", "handoff_sha256", "source",
                    "queue", "slice", "dma", "capacity16_hex", "events"), "E_UFS_FIELDS")
    xa.same(log["identity"], ctx["identity"], "E_UFS_IDENTITY")
    need(log["schema"] == SCHEMA and log["source"] == "detached-ufs-log" and
         log["record_sha256"] == ctx["manifest_sha256"] and
         log["handoff_sha256"] == ctx["handoff_sha256"], "E_UFS_BINDING")
    q, s, dma = log["queue"], log["slice"], log["dma"]
    ids = ("epoch", "media", "lun")
    xa.fields(q, (*ids, "mode", "queues", "depth", "qid", "sq_first", "cq_first",
                  "serial", "idle_before", "idle_after"), "E_UFS_QUEUE_FIELDS")
    xa.fields(s, (*ids, "source", "slice_first", "slice_end", "first_read", "requested_blocks",
                  "protected_lba", "capacity_sha256"), "E_UFS_SLICE_FIELDS")
    xa.fields(dma, (*ids, "source", "bank", "translation", "page", "address_bits", "lease_start",
                    "lease_end", "lease_ns", "release_ns", "pages", "exclusive"), "E_UFS_DMA_FIELDS")
    need(all(q[k] is True for k in ("serial", "idle_before", "idle_after")), "E_UFS_UNKNOWN_QUEUE")
    need(s["source"] == "explicit-normal-readonly-slice" and
         dma["source"] == "observed-page-map" and dma["exclusive"] is True, "E_UFS_UNKNOWN_OWNER")
    need(all(uint(d[k]) == uint(q[k]) for k in ids for d in (s, dma)), "E_UFS_EPOCH")
    need(dma["bank"] in ("Bank0", "Bank1") and
         dma["page"] == ctx["identity"]["page_size"], "E_UFS_BANK")
    cap = wire(log["capacity16_hex"], 32)
    need(rec.digest(cap) == s["capacity_sha256"], "E_UFS_CAPACITY_HASH")
    data = dict(handoff_ns=ctx["stamp"], takeover_ns=ctx["takeover"],
                mode=MODE.get(q["mode"], 0), translation=TRANSLATION.get(dma["translation"], 0),
                capacity16=cap)
    for src, keys in ((q, ("epoch", "media")),
                      (s, ("slice_first", "slice_end", "first_read", "requested_blocks")),
                      (dma, ("lease_start", "lease_end", "lease_ns", "release_ns"))):
        data.update({key: uint(src[key]) for key in keys})
    for src, keys in ((q, ("lun", "queues", "depth", "qid", "sq_first", "cq_first")),
                      (dma, ("page", "address_bits"))):
        data.update({key: uint(src[key], (1 << 32)-1) for key in keys})
    maps, cuts, events = dma["pages"], s["protected_lba"], log["events"]
    need(type(maps) is list and 2 <= len(maps) <= 17 and type(cuts) is list and
         2 <= len(cuts) <= 8192 and type(events) is list and 2 <= len(events) <= 65,
         "E_UFS_COUNT")
    for row in maps:
        xa.fields(row, ("physical", "bus"), "E_UFS_MAP_FIELDS")
    for row in cuts:
        xa.fields(row, ("begin", "end"), "E_UFS_CUT_FIELDS")
    formatted = []
    for row in events:
        u64 = ("epoch", "media", "prepared_ns", "submitted_ns", "completed_ns", "checked_ns",
               "lba", "data_bus", "request_token", "completion_token")
        u32 = ("index", "lun", "tag", "qid", "sq_slot", "cq_slot", "blocks",
               "requested_bytes", "received_bytes")
        xa.fields(row, (*u64, *u32, "operation", "direction", "finished", "guard_before_sha256",
                        "guard_after_sha256", "cache_synchronized", "completion_hex", "response_hex"),
                  "E_UFS_EVENT_FIELDS")
        need(row["cache_synchronized"] is True, "E_UFS_CACHE")
        ev = {k: uint(row[k]) for k in u64}
        ev.update({k: uint(row[k], (1 << 32)-1) for k in u32})
        ev.update(op=OP.get(row["operation"], 0), direction=int(row["direction"] == "from-device"),
                  finished=int(row["finished"] is True),
                  guards_match=int(inp.sha(row["guard_before_sha256"]) == inp.sha(row["guard_after_sha256"])),
                  completion=wire(row["completion_hex"], 20), response=wire(row["response_hex"], 32))
        formatted.append(ev)
    return dict(session=data, eligible=ctx["slots"][dma["bank"]], denied=ctx["denied"],
                protected=[(uint(x["begin"]), uint(x["end"])) for x in cuts],
                pages=[(uint(x["physical"]), uint(x["bus"])) for x in maps], events=formatted)


def dma_check(s, pages, eligible, denied):
    pg, start, end = s["page"], s["lease_start"], s["lease_end"]
    width, mode = s["address_bits"], s["translation"]
    need(pg in m.PAGES and start < end and start % pg == 0 and
         end-start == (len(pages)+2)*pg and (len(pages)-1)*pg <= 65536 and
         width in (32, 64) and mode in (1, 2), "E_UFS_APERTURE")
    # The surrounding two guards must fit the same contiguous PA aperture.
    need(any(lo <= start < end <= hi for lo, hi in eligible) and
         not m.intersect([(start, end)], denied), "E_UFS_EXCLUSION")
    bus = pages[0][1]
    need(pg <= bus and bus % pg == 0 and bus+(len(pages)+1)*pg <= min(m.MAX, 1 << width) and
         ((mode == 1) == (bus == start+pg)), "E_UFS_BUS_WIDTH")
    need(pages == [(start+(i+1)*pg, bus+i*pg) for i in range(len(pages))], "E_UFS_TRANSLATION")


def completion(mode, e, ucd):
    """Compare detached post-completion fields. No command layout is emitted."""
    if mode == 1:
        ocs, address, *layout = struct.unpack("<IQ4H", e["completion"])
        need(address == ucd, "E_UFS_LEGACY_UCD")
    else:
        address, *layout, ocs = struct.unpack("<Q4HI", e["completion"])
        need((address & ~127) == ucd and (address & 127) == e["qid"], "E_UFS_MCQ_UCD")
    need(layout == [128, 128, 1, 256] and ocs == 0, "E_UFS_COMPLETION")
    reply = e["response"]
    need(1 <= e["tag"] <= 255 and tuple(reply[:4]) == (0x21, 0, e["lun"], e["tag"])
         and not any(reply[4:]), "E_UFS_RESPONSE")


def compare(norm):
    s, events, pages = norm["session"], norm["events"], norm["pages"]
    need(s["media"] > 0 and s["epoch"] > 0 and s["lun"] <= 3 and
         0 < s["handoff_ns"] < s["lease_ns"] < s["release_ns"] and
         (not s["takeover_ns"] or s["release_ns"] < s["takeover_ns"]), "E_UFS_SESSION")
    mode, depth, qid = s["mode"], s["depth"], s["qid"]
    need(((mode == 1 and s["queues"] == 1 and depth <= 32 and s["sq_first"] == s["cq_first"])
          or (mode == 2 and s["queues"] <= 16 and depth <= 64)) and
         qid < s["queues"] and max(s["sq_first"], s["cq_first"]) < depth, "E_UFS_QUEUE")
    dma_check(s, pages, norm["eligible"], norm["denied"])
    previous, token, read, capacity = s["lease_ns"], 0, 0, None
    for i, e in enumerate(events):
        need(e["direction"] == 1 and e["op"] == (2 if i else 1), "E_UFS_READ_ONLY")
        need(all(e[k] == s[k] for k in ("epoch", "media", "lun", "qid")) and
             token < e["request_token"] == e["completion_token"] and
             e["index"] == i+1, "E_UFS_EVENT_ID")
        offset = i if mode == 2 else 0
        need(all(e[ring+"_slot"] == (s[ring+"_first"]+offset) % depth for ring in ("sq", "cq")),
             "E_UFS_QUEUE_POSITION")
        need(previous < e["prepared_ns"] < e["submitted_ns"] < e["completed_ns"] <
             e["checked_ns"] < s["release_ns"], "E_UFS_EVENT_CLOCK")
        token, previous = e["request_token"], e["checked_ns"]
        need(e["finished"] and e["guards_match"] and e["data_bus"] == pages[1][1] and
             e["received_bytes"] == e["requested_bytes"], "E_UFS_UNFINISHED")
        completion(mode, e, pages[0][1])
        if not i:
            need(e["blocks"] == e["lba"] == 0 and e["received_bytes"] == 32,
                 "E_UFS_CAPACITY_EVENT")
            last, block = struct.unpack_from(">QI", s["capacity16"])
            capacity = (last+1)*block
            need(8 <= last and block == BLOCK and capacity <= 512*mu.G and
                 not any(s["capacity16"][12:]), "E_UFS_CAPACITY")
            lo, hi = s["slice_first"], s["slice_end"]
            need(0 < lo <= s["first_read"] < s["first_read"]+s["requested_blocks"] <= hi <= last,
                 "E_UFS_SLICE")
            cuts = norm["protected"]
            need(cuts[0][0] == 0 and cuts[-1][1] == last+1 and
                 all(a < b and (not j or cuts[j-1][1] <= a) for j, (a, b) in enumerate(cuts)) and
                 not m.intersect(cuts, [(lo, hi)]), "E_UFS_PROTECTED")
        else:
            need(1 <= e["blocks"] <= 16 and e["lba"] == s["first_read"]+read and
                 e["requested_bytes"] == e["blocks"]*BLOCK <= (len(pages)-1)*s["page"],
                 "E_UFS_READ_LENGTH")
            read += e["blocks"]
            need(read <= s["requested_blocks"], "E_UFS_OVERRUN")
    need(read == s["requested_blocks"], "E_UFS_SHORT")
    return dict(capacity_bytes=capacity, read_bytes=read*BLOCK, read_count=len(events)-1,
                protected_bytes=s["lease_end"]-s["lease_start"], map_pages=len(pages))


def evaluate(raw, blobs, expected, log_bytes, log_digest, *, kind, handoff_only=False):
    try:
        need(type(log_bytes) is bytes and 0 < len(log_bytes) <= rec.MAX_BYTES and
             rec.digest(log_bytes) == inp.sha(log_digest), "E_UFS_LOG_DIGEST")
        ctx = context(raw, blobs, expected, kind=kind, handoff_only=handoff_only)
        log = rec.parse_json(log_bytes)
        result = compare(normalize(ctx, log))
        return dict(**SAFE, kind=kind, status="synthetic-only" if kind == "synthetic" else "record-consistent",
                    queue_log=log["queue"]["mode"], scope="detached-serial-log",
                    translation=log["dma"]["translation"], xnu_overlap_checked=not handoff_only,
                    counts=result, reasons=[])
    except (ValueError, TypeError, KeyError, IndexError, OSError, OverflowError,
            RecursionError, AttributeError) as exc:
        return dict(**SAFE, status="blocked", reasons=handoff.refusal(exc)["reasons"])


def capture(directory, expected, log_digest, handoff_only=False):
    try:
        inp.sha(log_digest)
        inputs = inp.files(directory, expected, handoff_only)
        path = inp._local_root(directory)/"ufs-log.json"
        info = path.lstat()
        need(stat.S_ISREG(info.st_mode) and not
             getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT, "E_UFS_FILE")
        return evaluate(*inputs, expected, rec.read_bytes(path), log_digest, kind="capture",
                        handoff_only=handoff_only)
    except (ValueError, OSError, TypeError, OverflowError) as exc:
        return dict(**SAFE, status="blocked", reasons=handoff.refusal(exc)["reasons"])


def source_report():
    """Compare the two UFS text blobs to the cached d205 tree. No downloads."""
    inputs = inp.sources()
    old = mu.ROOT/"refs/ayyy7128/Mu-XringO1"/mu.OLD
    current = old.parent/mu.MU
    index = (current/".index").read_text("utf8")
    fixed = {
        "O1UfsDxe.c": "fb62477bc545768344788b4878fabaa896beb2bb8fe3288ae4c8e53cc21d6616",
        "O1UfsTransport.h": "d9f20498bdbd76fd8f578308e8ddbf404413a277626e414127671c809dad3d6d",
    }
    evidence = {}
    for leaf, digest in fixed.items():
        path = "Silicon/Xring/O1Pkg/Drivers/O1UfsDxe/"+leaf
        blob = (old/path).read_bytes()
        oid = sha1(b"blob "+str(len(blob)).encode()+b"\0"+blob).hexdigest()
        need(rec.digest(blob) == digest and f"100644 blob {oid}\t{path}" in index.splitlines(),
             "E_UFS_SOURCE")
        evidence[path] = dict(blob=oid, sha256=digest, matches_new_tree=True)
    mi = "0b426219a9a24b56c1593ebc84edb8a3f3b897b0"
    rel = "xring-dts/O1/soc/O1_ufs.dtsi"
    dts = (mu.ROOT/"refs/MiCode/Xiaomi_Kernel_OpenSource"/mi/rel).read_bytes()
    need(rec.digest(dts) == "eb8ab64a1740ac0698934fa278df6104a293e93f13e1f62fd6c97c2d0cb4c918",
         "E_UFS_DTS")
    cfg = {k: int(v) for k, v in re.findall(r"xring,ufs-(mcq-[a-z-]+|esi-enabled)\s*=\s*<(\d+)>",
                                           dts.decode("utf8"))}
    need(cfg == {"mcq-enabled": 1, "mcq-nr-hwq": 16, "mcq-q-depth": 64, "esi-enabled": 1},
         "E_UFS_QUEUE_PROFILE")
    return dict(**SAFE, status="source-only", old_commit=mu.OLD, current_commit=inputs["mu_revision"],
                ufs=evidence, micode_commit=mi, dts_path=rel, dts_sha256=rec.digest(dts),
                board_declaration=cfg, hardware_mode_inferred=False, compiled=False)


def render(report):
    lines = ["# O80 UFS 与动态内存交接", "", "状态 **"+report["status"]+"**。",
             "", "只核对脱敏的既有记录。未探测介质、访问分区、生成设备命令或设置 DMA。", ""]
    if report["status"] == "blocked":
        lines += ["- "+code for code in report["reasons"]]
    elif report["status"] == "source-only":
        lines += ["旧锁两份 UFS 文本逐字节匹配 d205 Git 树。MiCode 声明 MCQ 16 队列、深度 64。"
                  "固件实际采用的队列模式未核实。"]
    elif "checks" in report:
        lines += ["以下均为人为指定的合成记录，容量和计数不代表实际配置。", "",
                  "| 页长/范围/Bank/队列/映射 | 只读日志字节 | 含两侧保护页的覆盖 B | 记录的映射页数 |",
                  "|---|---:|---:|---:|"]
        for k, v in report["checks"].items():
            lines.append(f'| {k} | {v["read_bytes"]:,} | {v["protected_bytes"]:,} | {v["map_pages"]} |')
    else:
        lines += [f'项目自有 C 跟 Python 独立比对，{report["accepted"]} 个合成有效样本，'
                  f'{report["rejected"]} 个预期拒绝样本。所有拒绝输出均清零。']
    return "\n".join(lines)+"\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--template", action="store_true")
    group.add_argument("--demo", action="store_true")
    group.add_argument("--check-sources", action="store_true")
    group.add_argument("--capture", type=Path)
    ap.add_argument("--manifest-sha256")
    ap.add_argument("--log-sha256")
    ap.add_argument("--handoff-only", action="store_true")
    args = ap.parse_args(argv)
    if args.capture is not None:
        out = capture(args.capture, args.manifest_sha256, args.log_sha256, args.handoff_only)
        print(rec.encode(out), end="")
    else:
        if args.manifest_sha256 or args.log_sha256 or args.handoff_only:
            ap.error("Capture arguments require --capture.")
        name = "demo" if args.demo else "sources" if args.check_sources else "template"
        pending = dict(**SAFE, status="blocked", reasons=["E_UFS_INCOMPLETE"])
        rec.publish(OUT, name, pending, render(pending))
        try:
            if args.demo:
                if __package__:
                    from . import ufs_handoff_demo as demo
                else:
                    import ufs_handoff_demo as demo
                out = demo.report()
            elif args.check_sources:
                out = source_report()
            else:
                blank = rec.parse_json(rec.read_bytes(mu.ROOT/"fixtures/ufs-handoff/log-template.json"))
                need(blank["schema"] == SCHEMA and blank["capacity16_hex"] is None and
                     blank["queue"]["mode"] is None and blank["dma"]["exclusive"] is None and
                     blank["slice"]["slice_first"] is None, "E_UFS_TEMPLATE")
                out = dict(**SAFE, status="blocked", kind="template", reasons=[
                    "E_NO_HANDOFF", "E_NO_CAPACITY_LOG", "E_NO_SLICE", "E_NO_TRANSLATION",
                    "E_NO_COMPLETION_LOG"])
        except (ValueError, TypeError, KeyError, IndexError, OSError, RecursionError) as exc:
            out = dict(**SAFE, status="blocked", reasons=handoff.refusal(exc)["reasons"])
        rec.publish(OUT, name, out, render(out))
        print(name, out["status"], out.get("example_count", ""), out.get("reasons", []))
    return 2 if out["status"] == "blocked" else 0


if __name__ == "__main__":
    sys.exit(main())
