"""Detached Mu d205 handoff and XNU page records. No device or firmware I/O."""
from pathlib import Path
import argparse
import re
import sys

if __package__:
    from . import handoff_record_inputs as inp
    from . import handoff_record_memory as memory
else:
    import handoff_record_inputs as inp
    import handoff_record_memory as memory

mu, m, xa, records = inp.mu, inp.m, inp.xa, inp.records
OUT = mu.ROOT/"reports/handoff-record"
TEMPLATE = mu.ROOT/"fixtures/handoff-record/record-template.json"
SAFE = dict(device_verified=False, boot_authorized=False, provenance_proven=False,
            xnu_owned_bytes=None, runtime_free_bytes=None, handoff_candidate_bytes=None,
            authorized_increment_bytes=0)


def refusal(exc):
    """No private paths, property names, serials or record contents in errors."""
    code = str(exc) if (type(exc) is ValueError or isinstance(exc, mu.fdt.SnapshotError)) else ""
    if not re.fullmatch(r"(?:E_[A-Z0-9_]{1,56}|[a-z][a-z_.]{1,56})", code):
        code = "E_MATERIAL_OR_INPUT"
    return dict(**SAFE, status="blocked", reasons=[code])


def evaluate(raw, blobs, expected, *, kind, handoff_only=False):
    """A capture can pass structural comparison only. No automatic trust upgrade."""
    try:
        m.need(type(handoff_only) is bool, "E_STAGE")
        ident, hashes = inp.manifest(raw, blobs, expected, kind, handoff_only)
        meta = records.parse_json(blobs["snapshot.json"])
        trace = records.parse_json(blobs["trace.json"])
        values, efi_ns = inp.provenance(ident, hashes, trace, meta, handoff_only)
        if kind == "capture":
            try:
                inp.sources()
            except OSError as exc:
                raise ValueError("E_SOURCE_FILES") from exc
        slots, report = memory.candidates(ident, blobs, values)
        if not handoff_only:
            account = xa.reconcile(ident, slots, inp.chain(ident, hashes), efi_ns,
                                   records.parse_json(blobs["xnu.json"]), hashes["xnu.json"],
                                   records.parse_json(blobs["free.json"]))
            m.need(account["managed_bytes"] <= report["candidate_bytes"], "E_OWNED_LIMIT")
            account["candidate_minus_managed_bytes"] = report["candidate_bytes"]-account["managed_bytes"]
            report["accounting"] = account
        result = dict(**SAFE, kind=kind, stage="handoff" if handoff_only else "handoff+xnu+free",
                      status="synthetic-only" if kind == "synthetic" else "record-consistent",
                      reasons=[], page_bytes=ident["page_size"], source_lock_verified=kind=="capture",
                      mu_revision=mu.MU, comparison=report, bank2_claimed_bytes=0)
        if kind == "capture":
            result["handoff_candidate_bytes"] = report["candidate_bytes"]
            if not handoff_only:
                result["xnu_owned_bytes"] = account["managed_bytes"]
                result["runtime_free_bytes"] = account["free_bytes"]
        return result
    except (ValueError, TypeError, AttributeError, KeyError, IndexError, OSError,
            OverflowError, RecursionError) as exc:
        return refusal(exc)


def capture(path, expected, handoff_only=False):
    try:
        raw, blobs = inp.files(path, expected, handoff_only)
        return evaluate(raw, blobs, expected, kind="capture", handoff_only=handoff_only)
    except (ValueError, TypeError, OSError, OverflowError, RecursionError) as exc:
        return refusal(exc)


def demo():
    if __package__:
        from .handoff_record_demo import bundle
    else:
        from handoff_record_demo import bundle
    cases = {}
    for pg in m.PAGES:
        for early in (False, True):
            for partial in (False, True):
                key = f"{pg}-" + ("early" if early else "late") + ("-handoff" if partial else "-full")
                result = evaluate(*bundle(page=pg, early=early, handoff_only=partial),
                                  kind="synthetic", handoff_only=partial)
                m.need(result["status"] == "synthetic-only", result["reasons"][0]
                       if result["reasons"] else "E_DEMO")
                cases[key] = result["comparison"]
    return dict(**SAFE, kind="synthetic", status="synthetic-only", cases=cases,
                loss_model="all ten pools located; illustrative kernel and free subsets only")


def render(doc):
    lines = ["# O80 脱敏交接与 XNU 页数核对", "", "状态 **"+doc["status"]+"**。",
             "", "本机仅做文件一致性检查。没有实机证据，交接、XNU 接管及运行期空闲量均为 null。", ""]
    if doc["status"] == "blocked":
        lines += ["- "+code for code in doc["reasons"]]
    elif doc["status"] == "synthetic-only":
        lines += ["下表全部为合成算例。XNU 及空闲页的输入由测试指定，不能推算平板实际容量。", "",
                  "| 场景 | 交接候选 B | 样本管理页数 | 样本空闲页数 | Bank2 B |",
                  "|---|---:|---:|---:|---:|"]
        for key, row in doc["cases"].items():
            acc = row.get("accounting", {})
            lines.append(f'| {key} | {row["candidate_bytes"]:,} | {acc.get("managed_pages","—")} | '
                         f'{acc.get("free_pages","—")} | {row["bank_bytes"]["Bank2"]} |')
    else:
        lines.append("已按 SHA-256 和 Git blob 核对本地 d205 源码及旧静态上限。未编译或执行下载的源码。")
    return "\n".join(lines)+"\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--template", action="store_true")
    mode.add_argument("--check-sources", action="store_true")
    mode.add_argument("--capture", type=Path, metavar="LOCAL_DIRECTORY")
    ap.add_argument("--manifest-sha256", help="independent digest of record.json")
    ap.add_argument("--handoff-only", action="store_true", help="accept an explicit five-file envelope")
    args = ap.parse_args(argv)
    if args.capture is not None:
        obj = capture(args.capture, args.manifest_sha256, args.handoff_only)
        # Capture input never publishes artifacts, copies, paths, ranges or identifiers.
        print(records.encode(obj), end="")
    else:
        if args.manifest_sha256 or args.handoff_only:
            ap.error("Capture options require --capture.")
        name = "demo" if args.demo else "sources" if args.check_sources else "template"
        pending = refusal(ValueError("E_INCOMPLETE"))
        records.publish(OUT, name, pending, render(pending))
        try:
            if args.demo:
                obj = demo()
            elif args.check_sources:
                obj = dict(**SAFE, status="source-only", **inp.sources())
            else:
                raw = records.read_bytes(TEMPLATE)
                tmp = records.parse_json(raw)
                m.need(tmp["schema"] == inp.VERSION and set(tmp["files"]) == set(inp.FULL)
                       and all(v is None for v in tmp["files"].values()), "E_TEMPLATE")
                payload = records.parse_json(records.read_bytes(TEMPLATE.with_name("payload-templates.json")))
                docs = payload["documents"]
                m.need(payload["kind"] == "template" and set(docs) == {
                    "trace.json", "snapshot.json", "xnu.json", "free.json"
                } and all(docs[k]["identity"] == tmp["identity"]
                          for k in ("trace.json", "xnu.json", "free.json")) and
                       docs["snapshot.json"]["live_complete"] is None and
                       docs["trace.json"]["prepi"]["parse_ok"] is None and
                       docs["xnu.json"]["managed_pages"] is None and
                       docs["free.json"]["free_pages"] is None, "E_PAYLOAD_TEMPLATE")
                obj = dict(**SAFE, kind="template", status="blocked", required_files=list(inp.FULL),
                           reasons=["E_NO_CAPTURE", "E_NO_XNU", "E_NO_FREE_COUNTER"])
        except (ValueError, TypeError, KeyError, IndexError, OSError, RecursionError) as exc:
            obj = refusal(exc)
        records.publish(OUT, name, obj, render(obj))
        print(name, obj["status"], obj.get("reasons", []))
    return 2 if obj["status"] == "blocked" else 0


if __name__ == "__main__":
    sys.exit(main())
