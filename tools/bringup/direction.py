"""Filter already recorded HW-200500C02 meter intervals for possible reverse supply.

No hardware operations. The observed role, controller indication and USB meter
direction are independent. DP mode alone is never used to infer a power role.
"""
from __future__ import annotations

import argparse
from collections import Counter
import ctypes as ct
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from .. import pd_session as session
from . import sources
from .restore import require

REFERENCE = {"repo":"ayyy7128/O1-WoA-Drivers","commit":"53150394898eae71ee6b1f9ccfbd0fa515a479e2","path":"drivers/battery/o1batt_core.h","blob":"acc0b979ee1ec8de761d5225a36894199a814e72","sha256":"7b4b629b6fd3064f80ae2faa97d8bcc5eef06f83717f8d17da5e63eed827e1e8"}
FLAGS = ("controller_valid", "pd_initialized", "boost_active", "boost_gpio", "dp_mode")
BYTES = ("cc_status", "charger_status")
LINK = ("sequence", "generation", "begin_ns", "end_ns", "exchange_sha256")
SAMPLE = set(LINK + FLAGS + BYTES + ("pd_flags", "power_role", "meter_flow"))
REPORT = sources.PROJECT / "reports/bringup/direction.json"


def sourcing(valid, ready, boost, gpio, charger, flags, cc):
    """Read-only interpretation of copied status, never a hardware control word."""
    indication = ready and not (cc & 16) and 2 in (cc & 3, (cc >> 2) & 3)
    return bool(boost or gpio or flags & 8 or (valid and charger & 2) or indication)


def verdict(row, meter):
    require(type(row) is dict and set(row) == SAMPLE, "direction sampling fields")
    require(all(type(row[k]) is type(meter[k]) and row[k] == meter[k] for k in LINK),
            "not the same meter interval")
    require(all(type(row[k]) is bool or row[k] is None for k in FLAGS), "direction flag shape")
    for k in BYTES + ("pd_flags",):
        require(row[k] is None or type(row[k]) is int and 0 <= row[k] < (1 << (32 if k == "pd_flags" else 8)),
                "direction evidence width")
    require(row["power_role"] in ("source", "sink", "unknown") and
            row["meter_flow"] in ("into_tablet", "out_of_tablet", "idle", "unknown"), "unknown enum")
    if row["power_role"] == "source" or row["meter_flow"] == "out_of_tablet" or sourcing(
        row["controller_valid"], row["pd_initialized"], row["boost_active"], row["boost_gpio"],
        row["charger_status"] or 0, row["pd_flags"] or 0, row["cc_status"] or 0
    ):
        return "outbound_or_conflicting"
    if (not row["controller_valid"] or not row["pd_initialized"] or
            any(row[k] is None for k in ("boost_active", "boost_gpio", "pd_flags", *BYTES)) or
            row["power_role"] != "sink" or row["meter_flow"] == "unknown"):
        return "insufficient"
    if not meter["usb_input_mW"] or row["meter_flow"] != "into_tablet":
        return "no_positive_input"
    return "inbound_candidate"


def review(raw, direction):
    """Reject mismatched capture/timing. A role reversal ends this attachment as sink evidence."""
    doc = session.parse_json(raw)
    base = session.review(doc)
    require(base["kind"] in ("synthetic", "observation") and base["terminal_record"] and
            base["contracts"], "need a completed recorded session")
    require(type(direction) is dict and set(direction) == {"schema", "kind", "session_sha256", "rows"}
            and direction["schema"] == "o80-power-direction-1" and direction["kind"] == base["kind"]
            and direction["session_sha256"] == session.digest(raw), "session binding")
    meters = [e for e in doc["capture"]["events"] if e["op"] == "meter"]
    samples = direction["rows"]
    require(type(samples) is list and len(samples) == len(meters) and meters, "incomplete direction trace")
    observed = {}
    for sample, meter in zip(samples, meters):
        reason = verdict(sample, meter)
        observed.setdefault(meter["generation"], []).append(reason)
    ended, stats, contracts = False, Counter(), []
    for contract in base["contracts"]:
        number = contract["generation"]
        states = observed.get(number, [])
        require(len(states) == contract["meter_intervals"], "meter count discrepancy")
        stats.update(states)
        if ended:
            label = "new_attachment_required"
        elif "outbound_or_conflicting" in states:
            ended, label = True, "reverse_supply_or_role_conflict"
        elif not states or "insufficient" in states or contract["controller_status_ns"] is None:
            label = "insufficient"
        elif "no_positive_input" in states or not contract["all_intervals_have_input"]:
            label = "no_positive_input"
        else:
            label = "inbound_candidate"
        ok = label == "inbound_candidate"
        contracts.append(dict(generation=number, protocol=contract["protocol"], verdict=label,
                              battery_net_positive=contract["positive_net_charge"] if ok else None))
    return dict(kind=base["kind"], session_valid=True, meter_bins=len(meters), per_sample=dict(stats),
                candidates=sum(c["verdict"] == "inbound_candidate" for c in contracts),
                contracts=contracts, verified_compatible_protocol=None, stable_input_watts=None,
                verified_65w_pd=None, verified_65w_pps=None, device_verified=False, writes=0)


def fixture(raw):
    doc = session.parse_json(raw)
    require(doc["kind"] == "synthetic", "examples require synthetic inputs")
    rows = []
    for event in doc["capture"]["events"]:
        if event["op"] == "meter":
            rows.append(dict({k: event[k] for k in LINK}, controller_valid=True, pd_initialized=True,
                             boost_active=False, boost_gpio=False, dp_mode=False, cc_status=17,
                             charger_status=0, pd_flags=0, power_role="sink", meter_flow="into_tablet"))
    return dict(schema="o80-power-direction-1", kind="synthetic", session_sha256=session.digest(raw), rows=rows)


def vectors():
    for valid, ready, boost, gpio, ctrl, pd in product((False, True), repeat=6):
        for cc in range(256):
            yield valid, ready, boost, gpio, int(ctrl)*2, int(pd)*8, cc


def native_header(file):
    """Compare only the upstream, side-effect-free predicate. No updater or device drivers are run."""
    raw = sources.load(file, REFERENCE["sha256"])
    pos = raw.index("static inline uint32_t o1batt_is_otg_vbus_sourcing(")
    stop = raw.index("\n}", pos)+2
    before = "#include <stdint.h>\ntypedef struct {uint32_t valid,reg_chg_ctrl;} O1BATT_SC6601A_SAMPLE;\n"
    after = r"""
uint32_t probe(uint32_t valid, uint32_t ready, uint32_t boost, uint32_t gpio,
               uint32_t ctrl, uint32_t flags, uint32_t cc) {
    const O1BATT_SC6601A_SAMPLE sc = {valid,ctrl};
    return o1batt_is_otg_vbus_sourcing(&sc,ready,boost,flags,cc,gpio);
}
"""
    with tempfile.TemporaryDirectory() as folder:
        obj = Path(folder)/"direction.so"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O2", "-std=c11", "-shared", "-fPIC",
                        "-fsanitize=undefined", "-fno-sanitize-recover=all", "-x", "c",
                        "-", "-o", str(obj)], text=True, input=before+raw[pos:stop]+after,
                       timeout=40, check=True)
        probe = ct.CDLL(str(obj)).probe
        probe.argtypes, probe.restype = [ct.c_uint32]*7, ct.c_uint32
        tested = 0
        for args in vectors():
            require(probe(*args) == int(sourcing(*args)), "reverse supply disagreement")
            tested += 1
    return tested


def examples():
    raw = session.read_bytes(session.FIX/"synthetic.json")
    result = {}
    changes = {"sink": (0, {}), "dp_with_input": (0, {"dp_mode": True}),
               "unpowered_adapter": (0, {"dp_mode": True, "boost_gpio": True}),
               "role_change": (5, {"power_role": "source"}),
               "missing_evidence": (0, {"boost_active": None}),
               "meter_reports_export": (0, {"meter_flow": "out_of_tablet"})}
    for key, (index, change) in changes.items():
        trace = fixture(raw)
        trace["rows"][index].update(change)
        answer = review(raw, trace)
        result[key] = dict(candidate_contracts=answer["candidates"],
                           outcomes=[c["verdict"] for c in answer["contracts"]])
    values = [sourcing(*args) for args in vectors()]
    return dict(predicate_vectors=len(values), positive_indications=sum(values), reference=REFERENCE,
                synthetic=True, examples=result, verified_compatible_protocol=None, verified_65w_pd=None,
                verified_65w_pps=None, device_verified=False, measured_input_watts=None, hardware_writes=0)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--session", type=Path)
    ap.add_argument("--direction", type=Path)
    choice = ap.add_mutually_exclusive_group()
    choice.add_argument("--check", action="store_true")
    choice.add_argument("--reference", type=Path)
    args = ap.parse_args()
    if args.session or args.direction:
        if not (args.session and args.direction) or args.reference or args.check:
            ap.error("use --session and --direction together, without example arguments")
        try:
            for path in (args.session, args.direction):
                require(path.absolute() == path.resolve(), "linked record")
            result = review(session.read_bytes(args.session), session.parse_json(session.read_bytes(args.direction)))
        except (ValueError, KeyError, AttributeError, TypeError, IndexError, OverflowError, OSError, RecursionError):
            print("blocked: invalid input or mismatched direction trace", file=sys.stderr)
            return 2
    else:
        result = examples()
        if args.reference:
            require(native_header(args.reference) == result["predicate_vectors"], "case count")
        if args.check:
            require(json.dumps(result, sort_keys=True) ==
                    json.dumps(json.loads(REPORT.read_bytes()), sort_keys=True), "stale examples")
            print("PASS reverse-power guard", result["predicate_vectors"])
            return 0
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
