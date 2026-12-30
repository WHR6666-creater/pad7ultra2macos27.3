"""Retail labels for the primary board and the original regression target.

These describe settings labels, never memory geometry, ownership or block counts.
"""
PRIMARY = (16, 1024)
LEGACY = (12, 512)
PAIRS = (LEGACY, PRIMARY)


def supported(ram, storage):
    return type(ram) is type(storage) is int and (ram, storage) in PAIRS


def profile_list():
    return [dict(ram_sku_gb=r, storage_sku_gb=s, role="primary" if (r, s) == PRIMARY else "regression",
                 hardware_verified=False, requires_fresh_inventory=True)
            for r, s in (PRIMARY, LEGACY)]
