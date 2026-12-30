"""Recheck the dual-SKU and work-reduction receipts on a standard-library-only host."""
from __future__ import annotations

import json
import re

from . import capacity, demand, efficiency
from .restore import require

G, M = capacity.G, capacity.M
PAGE = 16384


def same(a, b):
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def profiles(native, geometry):
    p = native["profiles"]
    require(p["synthetic"] is True and p["bootable"] is p["device_verified"] is False and
            p["measured_free_bytes"] is p["real_memory_bytes"] is None and
            (p["total_trials"], p["total_maps"]) == (1152, 2304) and
            len(p["cases"]) == len(capacity.SPLITS), "profile scope")
    baseline = native["replay"]["first"]
    for (ram, main), row in zip(capacity.SPLITS, p["cases"]):
        example = capacity.example_source(ram, main)
        data = capacity.example(example, "receipt")
        bound = capacity.review(data, capacity.model_record(data))["pages"][str(PAGE)]
        require((row["trials"], row["maps"], row["seed"]) == (192, 384, 26014408)
                and re.fullmatch(r"[0-9a-f]{64}", row["trace_sha256"]), "profile replay")
        require(same([row[k] for k in ("ram_gib", "storage_gb", "main_gib", "high_gib",
                                       "high_granted_bytes")],
                     [ram, example["storage"], main, ram-3-main, 0]), "changed bank shape")
        offset = baseline["load_offset"]
        window = (main*G - 192*M - 8192 - offset) // (2*M) * (2*M)
        used = (geometry["memory_span"] + PAGE-1)//PAGE*PAGE + 3*PAGE
        head = (used + max(32*M, window//64) + PAGE-1)//PAGE*PAGE
        first = dict(attempts=1, bank0=bound["bank0"], bank1_lower=0, head=head,
                     load_offset=offset, main=window, window=window, used=used,
                     upper_withheld=bound["bank1"] - (offset//PAGE)*PAGE - window,
                     total=window+bound["bank0"])
        require(same(row["first"], first) and row["after_head"] == first["total"]-head and
                row["after_head"] < first["total"] <= bound["upper_before_layout"] and
                bound["bank2"] == 0, "inconsistent loader budget")
    require(same(p["cases"][0]["first"], baseline) and
            p["cases"][0]["trace_sha256"] == p["cases"][1]["trace_sha256"],
            "high RAM changed low selection")


def power(result):
    require(result["synthetic"] is True and result["device_verified"] is False and
            result["panel_refresh_changed"] is False and result["hardware_writes"] == 0 and
            result["measured_watts"] is result["battery_life_hours"] is None, "power scope")
    clocks = result["demand"]
    require(clocks["actual_frequency_hz"] is clocks["measured_savings"] is None and
            clocks["hardware_votes_issued"] == 0 and clocks["cases"] == 4096 and
            clocks["observations_per_case"] == 4 and clocks["confirmation_samples"] == 3 and
            same(clocks["supported_counts"], list(map(len, demand.board_table()))) and
            clocks["source_points"] == 54 and clocks["omitted_above_product_max"] == 3 and
            clocks["score_trace_sha256"] == "9fa98f482c07ced8459d79529f419a76970571ae0bc23d20b246c6f12273323f",
            "frequency comparisons")
    require(same(clocks["decisions"], [
        dict(group=i, lower=n, unchanged=1024-n, bad_samples_rejected=1024)
        for i, n in enumerate((145, 143, 185, 290))]), "frequency outcomes")
    idle = result["idle"]
    require(idle["hardware_entered"] is False and idle["source_sha256"] == efficiency.CPU_SOURCE and
            same(idle["cpu_groups"], efficiency.CPUS) and same(idle["timing_us"], efficiency.TIMES) and
            (idle["cases"], idle["awake"], idle["core_hints"], idle["cluster_hints"]) ==
            (38400, 37440, 940, 20), "idle comparisons")
    timers = result["timers"]
    grouped = dict(requests=32, before=32, after=8, deferred=24, worst_delay_us=5000,
                   hard_deadline_misses=0)
    require(same(timers, dict(brute_force_sets=512, aligned=grouped, reversed=grouped,
                              strict=dict(grouped, after=32, deferred=0, worst_delay_us=0))),
            "wake schedule")
    require(same(result["damage"], dict(trials=640, pixels_including_padding=630711, differing_pixels=0)),
            "damage tests")
    counts = {"reading": (1, 0), "typing": (1, 11), "video24": (24, 0), "no_history": (120, 0)}
    frame = 3200*2136*4
    require(set(result["frames"]) == set(counts), "scene set")
    for name, (full, partial) in counts.items():
        require(same(result["frames"][name], dict(events=120, full=full, partial=partial,
            skipped=120-full-partial, reference_bytes=120*frame,
            written_bytes=full*frame + partial*320*40*4, stale_frames=0)), "frame work: "+name)
