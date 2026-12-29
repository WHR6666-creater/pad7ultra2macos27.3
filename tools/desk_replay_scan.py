"""One display epoch: scan events, TE edges, submissions and GPU completions.

All times are elapsed nanoseconds. No source is inferred from its frequency.
"""
import json
from pathlib import Path

if __package__:
    from . import gop_panels
    from .os_records import digest, read_bytes, parse_json
else:
    import gop_panels
    from os_records import digest, read_bytes, parse_json

ROOT = Path(__file__).resolve().parents[1]
PANEL_HASH = "73417b9be69d0cdb99e40856c21a1ad68c03a6518096f1c92ed88cbe3096adb5"
DAY = 86_400_000_000_000
MAX32, MAX64 = (1 << 32) - 1, (1 << 64) - 1
MAX_ROWS = 8192
MODES = (60, 90, 120)


def require(ok, why):
    if not ok:
        raise ValueError("desk." + why)


def integer(x, low=0, high=MAX64):
    return type(x) is int and low <= x <= high


def fields(obj, names, why):
    require(type(obj) is dict and obj.keys() == set(names), why)


def vector(x, size):
    return type(x) is list and len(x) == size


def panels():
    raw = parse_json(read_bytes(ROOT / "fixtures/input/panel-timings.json"))
    sha = digest(json.dumps(raw, sort_keys=True, separators=(",", ":")).encode("ascii"))
    require(sha == PANEL_HASH and raw["commit"] == gop_panels.PIN and raw["board"] == "O80",
            "panel_fixture")
    return raw


def cadence(rows, hz=0):
    """Rows are [serial, t_ns, presentation_ordinal]. Identical duplicates
    are counted once. A serial gap never manufactures missing timestamps.
    """
    require(type(hz) is int and hz in (0, *MODES), "mode")
    require(type(rows) is list and 1 <= len(rows) <= MAX_ROWS, "row_count")
    unique = []
    duplicates = missing = repeats = outliers = longest = 0
    for row in rows:
        require(vector(row, 3) and integer(row[0], 0, MAX32) and integer(row[1])
                and integer(row[2], 0, MAX32), "sample")
        if unique:
            if row == unique[-1]:
                duplicates += 1
                continue
            n, t, frame = row
            previous, before, previous_frame = unique[-1]
            require(n > previous and t > before and frame >= previous_frame and
                    bool(frame) == bool(previous_frame), "order")
            require(t - unique[0][1] <= DAY, "span")
            gap, interval = n - previous - 1, t - before
            missing += gap
            repeats += int(gap == 0 and frame != 0 and frame == previous_frame)
            longest = max(longest, interval)
            outliers += int(hz != 0 and not 900_000_000 <= interval * hz <= 1_100_000_000)
        unique.append(row)
    span = unique[-1][1] - unique[0][1]
    steps = len(unique) - 1
    rate = (steps * 1_000_000_000_000 + span // 2) // span if steps else None
    match = (hz != 0 and steps >= hz and not (duplicates or missing or outliers)
             and steps * 980_000_000 <= span * hz <= steps * 1_020_000_000)
    return {"samples": len(unique), "duplicates": duplicates, "missing": missing,
            "repeated_frames": repeats, "off_period": outliers, "longest_interval_ns": longest,
            "elapsed_ns": span, "rate_millihz": rate, "cadence_match": match}


def read_submissions(seg):
    """An ordinal is assigned at each WindowServer submission within one epoch.
    No reuse of GPU job IDs. A missing completion stays explicitly unresolved.
    """
    rows = seg["presents"]
    require(type(rows) is list and len(rows) <= MAX_ROWS, "presents")
    require(seg["compositor"] in ("unknown", "software", "g925"), "compositor")
    first, end = seg["begin_ns"], seg["end_ns"]
    previous = first - 1
    seen = set()
    submits = {}
    for ordinal, row in enumerate(rows, 1):
        require(vector(row, 5), "present_fields")
        idx, t, job, start, done = row
        require(integer(idx) and idx == ordinal and integer(t, previous + 1, end), "present_order")
        previous = t
        if job is None:
            require(start is None and done is None, "orphan_gpu")
        else:
            require(seg["compositor"] == "g925" and integer(job, 1, MAX32) and
                    job not in seen and integer(start, t, end) and
                    (done is None or integer(done, start, end)), "gpu_job")
            seen.add(job)
        submits[idx] = (t, done)
    return submits


def display_epoch(seg, panel_data, build_id):
    """Correlate each reported scan with a specific preceding submission.
    Return a summary, submission time map and first scan time map for input joins.
    """
    hz = seg["mode_hz"]
    require(type(hz) is int and hz in MODES and integer(build_id, 0, 255), "panel_mode")
    variant = panel_data["selection"].get(f"0x{build_id:02X}")
    require(variant is not None, "unknown_panel")
    expected_te = panel_data["variants"][variant]["timings"][str(hz)]["te-rate"]
    require(gop_panels.evaluate_capture(panel_data, build_id, hz, expected_te) == variant, "panel")
    source = seg["scan_source"]
    scans, edges = seg["scans"], seg["te"]
    require(source in ("hardware_vsync", "dpu_scanout", "unobserved") and type(scans) is list
            and bool(scans) == (source != "unobserved"), "scan_source")
    require(type(edges) is list and len(edges) <= MAX_ROWS and all(vector(v, 2) for v in edges), "te")
    scan = cadence(scans, hz) if scans else None
    te = cadence([[n, t, 0] for n, t in edges], expected_te) if edges else None
    for stream in (scans, edges):
        if stream:
            require(seg["begin_ns"] <= stream[0][1] and stream[-1][1] <= seg["end_ns"], "epoch_bounds")
    submissions = read_submissions(seg)
    first_scans = {}
    gpu_done = 0
    for _, at, index in scans:
        if not index or index in first_scans:
            continue
        require(index in submissions and submissions[index][0] <= at, "scan_before_submit")
        completion = submissions[index][1]
        if completion is not None:
            require(completion <= at, "scan_before_completion")
            gpu_done += 1
        first_scans[index] = at

    observed = len(first_scans)
    # Identical timestamp streams cannot independently corroborate scanout.
    times = [row[1] for row in scans]
    duplicated_clock = bool(len(times) >= 2 and
                            (times == [row[1] for row in edges] or
                             (type(seg["touch"]) is list and
                              all(vector(row, 3) for row in seg["touch"]) and
                              times == [row[1] for row in seg["touch"]])))
    incomplete = bool(scan and (scan["missing"] or scan["off_period"] or duplicated_clock))
    # Untagged scan events or missing counters cannot prove a specific frame drop.
    skipped = (max(first_scans) - min(first_scans) + 1 - observed) if observed else None
    rate = None
    if observed and scan["elapsed_ns"] and not incomplete:
        span = scan["elapsed_ns"]
        rate = ((observed - 1) * 1_000_000_000_000 + span // 2) // span
    scan_match = bool(scan and scan["cadence_match"] and not duplicated_clock)
    te_match = bool(te and te["cadence_match"])
    unique_match = bool(scan_match and observed == scan["samples"] and skipped == 0)
    summary = {
        "variant": variant, "mode_hz": hz, "expected_te_hz": expected_te,
        "scan_source": source, "scan": scan, "te": te,
        "physical_timing_match": scan_match if scan else None, "identical_timestamps": duplicated_clock,
        "te_timing_match": te_match if te else None,
        "submitted": len(submissions), "tagged_scanned": observed,
        "presentation_millihz": rate,
        "skipped_presentations": None if incomplete else skipped,
        "unresolved_between_scans": skipped if incomplete else None,
        "before_first_scan_id": min(first_scans) - 1 if observed else None,
        "pending_after_last_id": len(submissions) - max(first_scans) if observed else None,
        "unique_each_scan": unique_match if observed else None,
        "matched_gpu_completions": gpu_done, "reported_compositor": seg["compositor"],
        "complete_gpu_correlations": gpu_done == observed if observed else None,
        "trace_supports_120_unique": bool(hz == 120 and unique_match and te_match),
    }
    return summary, submissions, first_scans
