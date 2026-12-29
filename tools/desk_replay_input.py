"""Replay normalized GT7997F samples and cover events into a logical desktop.

No text, OS event injection or driver installation. RX68 is synthetic only.
Redacted observations carry link state and one anonymous test button.
"""
from bisect import bisect_right
from collections import Counter
import re

if __package__:
    from . import input_pogo as pogo, input_replay as touch
    from .desk_replay_scan import cadence, fields, integer, require, vector, MAX32, MAX_ROWS
else:
    import input_pogo as pogo
    import input_replay as touch
    from desk_replay_scan import cadence, fields, integer, require, vector, MAX32, MAX_ROWS

TARGETS = ("desktop", "word", "pdf", "chatgpt", "codex_cli", "codex_desktop")
ACK_KEYS = {"capture_id", "epoch", "source", "seq", "slot", "kind", "phase",
            "contact_id", "point", "received_ns", "present_id"}


def distribution(values):
    """Integer nearest-rank percentiles. Never interpolate unavailable times."""
    if not values:
        return None
    rows = sorted(values)
    return {"n": len(rows), "min": rows[0], "median": rows[(len(rows)-1)//2],
            "p95": rows[(95 * len(rows) - 1)//100], "max": rows[-1]}


def records(seg, source):
    rows = seg[source]
    size = 3 if source == "touch" else 4
    require(type(rows) is list and len(rows) <= MAX_ROWS, "input_size")
    for row in rows:
        require(vector(row, size) and integer(row[0], 1, MAX32) and
                integer(row[1], seg["begin_ns"], seg["end_ns"]), "input_row")
    stats = cadence([[r[0], r[1], 0] for r in rows]) if rows else None
    unique = []
    for row in rows:
        if unique and row[0] == unique[-1][0]:
            require(row == unique[-1], "duplicate_payload")
        else:
            unique.append(row)
    return unique, stats


def project_contact(event, physical, desktop):
    # Follow the absolute HID coordinates to the app. Also compare the direct
    # pixel conversion so ordinary 16-bit quantization is visible on its own.
    point = []
    difference = []
    for axis, pixels, logical in zip(("x", "y"), physical, desktop):
        app_px = touch.project(event[axis + "_absolute"], 1, 65536, logical)
        direct = touch.project(event[axis], 1, pixels, logical)
        point.append(app_px)
        difference.append(abs(app_px - direct))
    return point, max(difference)


def logical_cover(cover, action, data):
    """Non-character test state only, no raw observed keyboard packets."""
    require(data is None and action in ("link_open", "test_down", "test_up"), "redacted_cover")
    old = cover.state
    if action == "link_open":
        require(not old.linked, "already_linked")
        new = pogo.State(linked=1)
    else:
        require(bool(old.linked), "unlinked_test_button")
        # A private logical bit for the anonymous test button. Never dispatched.
        new = pogo.State(linked=1, keys=((0x45 if action == "test_down" else 0), 0, 0, 0, 0, 0))
    cover.state = new
    return {"status": "active", "events": pogo.transitions(old, new)}


def replay_inputs(seg, tuning, kind, mirror=None):
    desktop = seg["desktop_px"]
    angle = seg["rotation"]
    config = touch.Tuning(rotation=angle, **tuning)
    tracker = touch.Tracker(config)
    physical = tracker.dimensions
    require(vector(desktop, 2) and all(integer(d, 2, p) for d, p in zip(desktop, physical))
            and desktop[0] * physical[1] == desktop[1] * physical[0], "desktop_scale")
    if mirror:
        mirror.start(config)
    pending = {}
    cutoffs = {"touch": [], "cover": []}
    phase_counts = Counter()
    quantization = 0
    touch_rows, touch_stats = records(seg, "touch")
    forced = Counter()

    def touch_frame(n, points):
        batch = tracker.frame(n, points)
        if mirror:
            mirror.touch(n, points, batch)
        return batch["events"]

    for n, at, points in touch_rows:
        if tracker.sequence and n != tracker.sequence + 1:
            cutoffs["touch"].append(at)
            forced["touch_gap"] += len(touch_frame(tracker.sequence + 1, []))
            tracker = touch.Tracker(config)
            if mirror:
                mirror.reset_touch(config)
        for slot, ev in enumerate(touch_frame(n, points)):
            xy, loss = project_contact(ev, physical, desktop)
            quantization = max(quantization, loss)
            key = ("touch", n, slot)
            pending[key] = (at, "touch", ev["phase"], ev["id"], xy)
            phase_counts["touch_" + ev["phase"]] += 1
    if tracker.previous:
        forced["touch_boundary"] += len(touch_frame(tracker.sequence + 1, []))
    require(not tracker.previous, "touch_release")

    cover = pogo.Cover()
    cover_rows, cover_stats = records(seg, "cover")
    last = connections = ignored = 0

    def drop(action):
        result = cover.step(event=action)
        if mirror:
            mirror.cover(action, None, cover.state)
        return result

    for n, at, action, data in cover_rows:
        if last and n != last + 1:
            cutoffs["cover"].append(at)
            forced["cover_gap"] += len(drop("transport_error")["events"])
        last = n
        before = bool(cover.state.linked)
        if action in ("closed", "disconnect", "transport_error", "unknown_posture"):
            require(data is None, "drop_data")
            result = drop(action)
        elif kind == "synthetic":
            require(action == "rx_open" and type(data) is str and
                    re.fullmatch("[a-fA-F0-9]{136}", data), "cover_payload")
            raw = bytes.fromhex(data)
            result = cover.step(raw, event=action)
            require(result["status"] != "malformed", "malformed_cover")
            if mirror:
                mirror.cover(action, raw, cover.state)
            if not before and result["status"] == "inactive":
                ignored += 1
        else:
            result = logical_cover(cover, action, data)
        connections += int(not before and cover.state.linked)
        if before and not cover.state.linked:
            cutoffs["cover"].append(at)
            forced["cover_link_loss"] += len(result["events"])
        for slot, ev in enumerate(result["events"]):
            event_type, phase = ev["kind"], ev.get("phase", "move")
            pending[("cover", n, slot)] = (at, event_type, phase, None, None)
            phase_counts[event_type + "_" + phase] += 1
    forced["cover_boundary"] += len(drop("sleep")["events"])
    require(cover.state == pogo.State(), "cover_release")
    return {
        "physical_px": list(physical), "desktop_px": desktop, "rotation": angle,
        "touch_reports": touch_stats, "cover_reports": cover_stats,
        "logical_events": len(pending), "phases": dict(sorted(phase_counts.items())),
        "max_hid_roundtrip_px": quantization, "connections": connections,
        "ignored_while_unlinked": ignored, "forced_releases": dict(sorted(forced.items())),
        "clean_at_boundary": True,
    }, pending, cutoffs


def correlate(seg, pending, submitted, scanned, cutoffs):
    """Only explicit application receipts can match input. A later frame
    alone cannot establish causation or an application's functional success.
    """
    acks = seg["receipts"]
    require(seg["application"] in TARGETS and type(acks) is list and len(acks) <= MAX_ROWS, "receipts")
    seen, last = set(), {}
    prev_time = seg["begin_ns"]
    delays, screen, dx, dy = [], [], [], []
    mismatch = unscanned = 0
    counts = Counter()
    for ack in acks:
        fields(ack, ACK_KEYS, "receipt_fields")
        require(ack["capture_id"] == seg["capture_id"] and integer(ack["epoch"]) and
                ack["epoch"] == seg["epoch"], "stale_receipt")
        source, n, slot = (ack[k] for k in ("source", "seq", "slot"))
        require(source in ("touch", "cover") and integer(n, 1, MAX32) and integer(slot), "receipt_key")
        key = (source, n, slot)
        require(key in pending and key not in seen, "missing_or_reused_event")
        require((n, slot) > last.get(source, (0, 0)), "receipt_order")
        last[source] = (n, slot)
        seen.add(key)
        at, event_type, phase, cid, expected = pending[key]
        received, pid = ack["received_ns"], ack["present_id"]
        require(integer(received, max(at, prev_time), seg["end_ns"]), "receipt_time")
        barriers = cutoffs[source]
        pos = bisect_right(barriers, at)
        require(pos == len(barriers) or received < barriers[pos], "late_after_reset")
        prev_time = received
        require(ack["kind"] == event_type and ack["phase"] == phase and
                ack["contact_id"] == cid and type(ack["contact_id"]) is type(cid), "receipt_identity")
        delays.append(received - at)
        counts[source] += 1
        actual = ack["point"]
        if expected is None:
            require(actual is None, "unexpected_point")
        else:
            require(vector(actual, 2) and all(integer(x, 0, extent-1)
                    for x, extent in zip(actual, seg["desktop_px"])), "point_bounds")
            dx.append(actual[0] - expected[0])
            dy.append(actual[1] - expected[1])
            mismatch += int(expected != actual)
        if pid is not None:
            require(integer(pid, 1, MAX32) and pid in submitted and
                    received <= submitted[pid][0], "receipt_after_submit")
            if pid in scanned:
                screen.append(scanned[pid] - at)
            else:
                unscanned += 1
    return {
        "application": seg["application"], "receipts": len(acks), "sources": dict(counts),
        "events_without_receipt": len(pending) - len(seen), "referenced_not_scanned": unscanned,
        "input_to_receipt_ns": distribution(delays), "input_to_first_linked_scan_ns": distribution(screen),
        "compared_points": len(dx), "coordinate_differences": mismatch,
        "delta_x_px": distribution(dx), "delta_y_px": distribution(dy),
        "max_axis_error_px": max(map(abs, dx + dy), default=None),
    }
