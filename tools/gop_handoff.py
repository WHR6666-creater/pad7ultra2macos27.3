"""Cross-check a GOP aperture against the same boot's O80 RAM and display reservations."""
if __package__:
    from .gop import checked_cli, inspect
    from .jinghu_memory import audit, identity, intersect, interval, subtract
else:
    from gop import checked_cli, inspect
    from jinghu_memory import audit, identity, intersect, interval, subtract


def check(obj):
    if not isinstance(obj, dict) or set(obj) != {"memory", "gop"}:
        raise ValueError("snapshots")
    gop, memory = obj["gop"], obj["memory"]
    layout = inspect(gop)
    ram = audit(memory)
    if ram["status"] != "evaluated":
        raise ValueError("memory_blocked")
    for k in ("board", "device", "kind", "build", "capture_id", "firmware"):
        if identity(gop.get(k)) != ram.get(k):
            raise ValueError("identity_mismatch_" + k)
    if layout["logical_format"] != "BGRX8":
        raise ValueError("unexpected_mu_format")
    aperture = [interval(layout["exclude"][0])]
    display, bank, forbidden, conventional = [], [], [], []
    for record in ram["records"]:
        span = interval(record)
        if record["group"] == "exclude":
            reasons = set(record["reason"].split("+"))
            source = record["source"]
            if (("framebuffer" in reasons and source.startswith("dt:/") and
                 reasons <= {"framebuffer", "reserved-memory", "no-map"}) or
                    (reasons == {"display"} and source == "metadata:live")):
                display.append(span)
            elif not (record["reason"] == "efi:reserved" or
                      reasons <= {"reserved-memory", "no-map", "memreserve"}):
                forbidden.append(span)
        elif record["group"] == "ram":
            if record["bank"] == "Bank0" and "reason" not in record:
                bank.append(span)
        elif record["group"] == "windows":
            if record.get("owner") == "conventional" and "reason" not in record:
                conventional.append(span)
            else:
                forbidden.append(span)
    if subtract(aperture, bank):
        raise ValueError("outside_declared_bank0")
    if subtract(aperture, display):
        raise ValueError("missing_display_reservation")
    if intersect(aperture, forbidden) or intersect(aperture, conventional):
        raise ValueError("inconsistent_ownership")
    checked = []
    for size, page in ram["pages"].items():
        for candidate in page["banks"].values():
            if intersect(aperture, [interval(r) for r in candidate["ranges"]]):
                raise ValueError("framebuffer_is_candidate")
        checked.append(int(size))
    return {**layout, "page_sizes_checked": sorted(checked),
            "source": "O80 same-capture RAM + GOP consistency",
            "scanout_after_exit_boot_services": None, "window_server": None}


if __name__ == "__main__":
    raise SystemExit(checked_cli(check))
