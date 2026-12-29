"""Exhaustive envelope check of the stored Huawei PPS APDO. No PD messages
are emitted or encoded. Values are arithmetic test coordinates only.
"""

from __future__ import annotations

if __package__:
    from . import charge_paths as cp
    from . import pps_audit as pd
else:
    import charge_paths as cp
    import pps_audit as pd

CASES = (
    ("three_amp", 3000, False, 60000),
    ("marked_five_amp", 5000, True, 65000),
    ("missing_marker", 5000, False, 65000),
    ("unknown_cable", 0, False, 65000),
)


def oracle(mv, ma, cable, marker, pdp):
    """Independent rectangular limits intersected with a known power bound."""
    if not cable:
        return False
    if mv < pd.FACTS["min_mv"] or mv > pd.FACTS["max_mv"]:
        return False
    usable_ma = min(3250, cable, 5000 if marker else 3000)
    return ma <= usable_ma and mv * ma <= pdp * 1000


def sweep(check=None):
    word = int(cp.load_matrix()["source_words"][-1], 16)
    counts = {}
    tests = 0
    for name, cable, marker, pdp in CASES:
        good = 0
        denied = 0
        for mv in range(pd.FACTS["min_mv"], pd.FACTS["max_mv"] + 1, 20):
            for ma in range(50, 5001, 50):
                valid = oracle(mv, ma, cable, marker, pdp)
                result = pd.compare(word, cable, int(marker), pdp, mv, ma)
                if (result == 0) != valid:
                    raise AssertionError(("reference", name, mv, ma, result))
                if check is not None and check(word, cable, int(marker), pdp, mv, ma) != result:
                    raise AssertionError(("C/Python", name, mv, ma))
                good += int(valid)
                denied += int(not valid)
                tests += 1
        counts[name] = {
            "within_test_envelope": good,
            "blocked": denied,
            "assumed_pdp_mw": pdp,
            "cable_ma": cable,
            "marker_5a": marker,
        }
    if tests != 352400 or counts["unknown_cable"]["within_test_envelope"]:
        raise AssertionError("PPS coverage")
    return dict(
        comparisons=tests,
        voltage_points=881,
        current_points=100,
        assumptions=counts,
        native_comparison=check is not None,
        kind="synthetic",
        device_verified=False,
        actual_pdp_mw=None,
        hardware_commands=0,
    )
