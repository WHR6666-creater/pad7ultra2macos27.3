"""Detached dual-system space model. No device, partition or image input."""
from __future__ import annotations

import json
from .restore import require

GB = 10**9
GIB = 1 << 30
FLOOR = 256 * GB
PRIMARY = "16+1TB"
REGRESSION = "12+512GB"
PROOFS = ("same_capture", "stock_intact", "ota_idle", "gpt_mirrored", "ownership_proven")


def accounting(*, drive, userdata, fs_size, fs_free, ota, separate, required, checks):
    """A scenario, never an allocation or permission to install.

    'separate' counts only independent previously provisioned storage.
    Bytes inside userdata, spare gaps and apparent free space are never added.
    """
    require(all(type(x) is int and 0 <= x < 1 << 64 for x in
                (drive, userdata, fs_size, fs_free, ota, separate, required)),
            "expected whole, non-negative byte counts")
    require(0 <= fs_free <= fs_size <= userdata and 0 < ota <= fs_size and
            userdata + separate < drive <= 1 << 44 and required > 0, "inconsistent layout")
    require(type(checks) is dict and set(checks) == set(PROOFS) and
            all(type(v) is bool for v in checks.values()), "incomplete checks")
    reserve = FLOOR + ota
    gap = max(0, reserve - fs_free)
    if not all(checks[k] for k in PROOFS[:-1]):
        result = "unknown"
    elif gap:
        result = "insufficient-hyperos-space"
    elif not separate or not checks["ownership_proven"]:
        result = "no-independent-volume"
    elif separate < required:
        result = "independent-volume-too-small"
    else:
        result = "capacity-only"
    return dict(result=result, minimum_free=FLOOR, ota_headroom=ota,
                shortfall=gap if result != "unknown" else None,
                candidate_capacity=separate if result == "capacity-only" else None,
                userdata_reallocated_bytes=0, install_authorized=False, bootable=False)


def scenarios():
    """Arbitrary synthetic sizes. The measured device fields stay empty."""
    base = dict(drive=896*GIB, userdata=320*GIB, fs_size=300*GIB, fs_free=272*GB,
                ota=16*GB, separate=448*GIB, required=384*GIB, checks=dict.fromkeys(PROOFS, True))
    samples = {
        "independent-at-floor": {},
        "one-byte-short": dict(fs_free=272*GB-1),
        "no-independent-area": dict(separate=0),
        "missing-owner": dict(checks=dict(base["checks"], ownership_proven=False)),
        "ota-in-progress": dict(checks=dict(base["checks"], ota_idle=False)),
        "independent-too-small": dict(required=448*GIB+1),
    }
    tests = {}
    for key, changed in samples.items():
        values = {**base, **changed}
        tests[key] = dict(synthetic=True, given=values, outcome=accounting(**values))
    return dict(device="jinghu", target="26C62", sku=PRIMARY, regression=REGRESSION,
                storage_floor_bytes=FLOOR, nominal_bytes=1000*GB,
                arithmetic_upper_bound_bytes=1000*GB-FLOOR, default_os="HyperOS",
                alternate_os="macOS", selection="manual-once", persistent_default_written=False,
                preserve_all_existing_partitions=True, resizing_supported=False,
                installed_storage_bytes=None, real_remaining_bytes=None, real_macos_bytes=None,
                device_accessed=False, device_verified=False, bootable=False,
                status="blocked", synthetic_cases=tests)


if __name__ == "__main__":
    print(json.dumps(scenarios(), sort_keys=True, indent=2))
