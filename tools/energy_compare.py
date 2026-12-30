"""Compare matched offline discharge records. No hardware interface or boot claim."""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
from fractions import Fraction
import json
from pathlib import Path
import sys

from . import energy_audit as energy
from .os_records import parse_json, read_bytes

ROOT = Path(__file__).resolve().parents[1]


def need(valid, reason):
    if not valid:
        raise ValueError("comparison."+reason)


def timestamp_ms(stamp):
    when = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
    return ((when.toordinal()*24 + when.hour)*3600 + when.minute*60 + when.second)*1000


def compare(before, after):
    """One pair per input row in the same order. Positive delta means less drain."""
    baseline, candidate = energy.review(before), energy.review(after)
    need(baseline["target"] == candidate["target"] and baseline["kind"] == candidate["kind"],
         "target_or_kind")
    need(before["runs"] and len(before["runs"]) == len(after["runs"]), "pair_count")
    kind = before["kind"]
    summaries = {}
    for row in baseline["trace_summaries"] + candidate["trace_summaries"]:
        need(row["capture_id"] not in summaries, "reused_capture")
        summaries[row["capture_id"]] = row
    seen, periods = set(), []
    groups = defaultdict(list)
    for a, b in zip(before["runs"], after["runs"]):
        left, right = summaries[a["capture_id"]], summaries[b["capture_id"]]
        need(a["workload"] == b["workload"] and a["conditions"] == b["conditions"], "load")
        need(left["duration_ms"] == right["duration_ms"] and
             a["sleep_residency_ms"] == b["sleep_residency_ms"], "duration")
        need(a["adapter"] == b["adapter"] == "unplugged" and
             "battery" in a["channels"] and set(a["channels"]) == set(b["channels"])
             and a["soc_scope"] == b["soc_scope"], "supply")
        need(a["firmware_sha256"] == b["firmware_sha256"], "firmware")
        if kind == "observation":
            for row in (a, b):
                need(row["log_sha256"] not in seen, "reused_log")
                seen.add(row["log_sha256"])
                start = timestamp_ms(row["at_utc"])
                periods.append((start, start + left["duration_ms"]))
        x, y = [s["channels"]["battery_discharge"]["energy_uj"] for s in (left, right)]
        need(x > 0 and y > 0, "missing_discharge")
        findings = []
        u, v = a["intervals"][0], b["intervals"][0]
        for key in ("charge_permille", "battery_temp_mC", "soc_temp_mC"):
            if u[key] is None or v[key] is None or u[key] != v[key]:
                findings.append(key)
        if left["limit_reason_ms"] != right["limit_reason_ms"]:
            findings.append("limit_state_changed")
        if any(t["limit_reason"] == "unknown" for t in a["intervals"]+b["intervals"]):
            findings.append("unknown_limit")
        key = (a["workload"], json.dumps(a["conditions"], sort_keys=True), a["firmware_sha256"],
               left["duration_ms"], a["soc_scope"], tuple(sorted(a["channels"])))
        groups[key].append((x, y, findings))

    periods.sort()
    need(all(a[1] <= b[0] for a, b in zip(periods, periods[1:])), "overlapping_logs")
    report = []
    for (workload, settings, _firmware, duration, _scope, _channels), rows in groups.items():
        old, new = (sum(v[i] for v in rows) for i in (0, 1))
        total = duration * len(rows)
        report.append(dict(workload=workload, conditions=json.loads(settings), pairs=len(rows),
                           duration_ms_each=duration,
                           baseline_mean_w=round(float(Fraction(old, total*1000)), 9),
                           candidate_mean_w=round(float(Fraction(new, total*1000)), 9),
                           discharge_difference_uj=old-new,
                           relative_reduction_percent=round(float(Fraction(100*(old-new), old)), 6),
                           reduced_pairs=sum(y < x for x, y, _ in rows),
                           increased_pairs=sum(y > x for x, y, _ in rows),
                           review_flags=sorted({r for _, _, findings in rows for r in findings})))
    return dict(kind=kind, target=baseline["target"], groups=report, device_verified=False,
                status="arithmetic-only", verified_savings_percent=None, verified_runtime_h=None,
                protection_policy="oem_unchanged")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--baseline", type=Path, required=True)
    ap.add_argument("--candidate", type=Path, required=True)
    args = ap.parse_args()
    try:
        def read(path):
            p = path.absolute()
            need(p == p.resolve() and p.is_relative_to(ROOT/"private"), "private_file")
            return parse_json(read_bytes(p))
        result = compare(read(args.baseline), read(args.candidate))
    except (ValueError, TypeError, OSError, OverflowError, KeyError, RecursionError):
        print("blocked: invalid or unmatched offline records", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
