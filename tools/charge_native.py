"""Check the portable O80 receiver against independent saved-event expectations."""

import ctypes as ct
import random

if __package__:
    from . import charge_paths as cp
else:
    import charge_paths as cp

U = ct.c_uint32
S = ct.c_int32
(
    ATTACH,
    CAPS,
    REQUEST,
    ACCEPT,
    READY,
    SAMPLE,
    REJECT,
    TRIP,
    RELEASE,
    DETACH,
    RESET,
    EXPIRE,
    ROLE_LOST,
) = range(1, 14)
OFF, ATTACHED, KNOWN, PENDING, ACCEPTED, OBSERVED, INHIBITED, FAULT = range(8)
OK, BAD_EVENT, STALE, BAD_PHASE, BAD_SOURCE, BAD_POINT, BAD_METER, GAP = range(8)


def fields(names):
    return [(k, U) for k in names.split()]


class Event(ct.Structure):
    _fields_ = (
        fields("attach_id sequence event cable_ma marker_5a source_pdp_mw count")
        + [("words", U * 7)]
        + fields("request_seen index kind mv ma usb_mw")
        + [("battery_mw", S)]
    )


class State(ct.Structure):
    _fields_ = (
        fields("attach_id sequence phase cable_ma marker_5a source_pdp_mw count")
        + [("words", U * 7)]
        + fields("kind mv ma observed_mw usb_mw")
        + [("battery_mw", S)]
        + fields("sample_valid fault protection_latched")
    )


def verify(ok, reason):
    if not ok:
        raise AssertionError(reason)


def exercise(lib):
    transmit = lib.jh_charge_event
    transmit.argtypes = (ct.POINTER(State), ct.POINTER(Event))
    data = cp.load_matrix()
    src = data["source_words"]
    low = data["reduced_words"]
    points = data["profiles"]
    cp.matrix(data)
    tally = dict(
        accepted_points_5a=0,
        accepted_points_3a=0,
        rejected_points_3a=0,
        events=0,
        state_event_pairs=0,
        negative_events=0,
        mutated_offer_sets=0,
    )

    def emit(s, typ, expected=OK, *, pos=None, source=None, **kv):
        e = Event(
            attach_id=kv.pop("aid", s.attach_id + 1 if typ == ATTACH else s.attach_id),
            sequence=kv.pop("seq", 1 if typ == ATTACH else s.sequence + 1),
            event=typ,
            **kv
        )
        if source is not None:
            e.count = len(source)
            for i, x in enumerate(source):
                e.words[i] = int(x, 16)
        if pos is not None:
            e.kind = 1 if pos["protocol"] == "pd_fixed" else 2
            e.index = pos["position"]
            e.request_seen = int(pos["request_word"], 16)
            e.mv = pos["mv"]
            e.ma = pos["ma"]
        before = bytes(e)
        rc = transmit(ct.byref(s), ct.byref(e))
        tally["events"] += 1
        verify(before == bytes(e) and rc == expected, (typ, rc, expected))
        if rc != 0:
            tally["negative_events"] += 1
            verify(
                s.phase == FAULT and s.fault == rc and not s.count,
                "failed state retained capabilities",
            )
        if s.phase != OBSERVED:
            verify(
                not (s.observed_mw or s.usb_mw or s.battery_mw or s.sample_valid), "stale contract"
            )
        if s.protection_latched:
            verify(s.phase in (INHIBITED, FAULT, OFF), "protection cleared without release")

    def boot(cable=5000, marker=1):
        s = State()
        emit(s, ATTACH, cable_ma=cable, marker_5a=marker)
        verify(s.phase == ATTACHED, "initial phase")
        return s

    def new(cable=5000, marker=1):
        s = boot(cable, marker)
        emit(
            s,
            CAPS,
            source=src if cable == 5000 else low,
            source_pdp_mw=65000 if cable == 5000 else 60000,
        )
        return s

    def ready(s, pt):
        emit(s, REQUEST, pos=pt)
        emit(s, ACCEPT)
        verify(not s.observed_mw, "no premature ready")
        emit(s, READY)
        verify(
            s.phase == OBSERVED
            and s.observed_mw == pt["mv"] * pt["ma"] // 1000
            and not s.sample_valid,
            "nominal watts",
        )

    for pt in points:
        for cable, marker in [(5000, 1), (3000, 0)]:
            s = new(cable, marker)
            if pt["ma"] > cable:
                emit(s, REQUEST, BAD_POINT, pos=pt)
                tally["rejected_points_3a"] += 1
            else:
                ready(s, pt)
                emit(s, SAMPLE, usb_mw=5200, battery_mw=1000)
                verify(
                    s.usb_mw == 5200 and s.battery_mw == 1000 and s.sample_valid,
                    "meter correlation",
                )
                emit(s, SAMPLE, usb_mw=2100, battery_mw=-100)
                verify(s.battery_mw == -100, "discharge while plugged")
                emit(s, DETACH)
                tally["accepted_points_5a" if marker else "accepted_points_3a"] += 1
    fixed5 = next(x for x in points if x["protocol"] == "pd_fixed" and x["ma"] == 2000)
    highest = next(
        x for x in points if x["protocol"] == "pps" and x["mv"] == 20000 and x["ma"] == 3250
    )
    fixed65 = next(x for x in points if x["protocol"] == "pd_fixed" and x["ma"] == 3250)
    for start in (highest, fixed65):
        s = new()
        emit(s, REQUEST, pos=start)
        emit(s, REJECT)
        ready(s, fixed5)
        verify(s.observed_mw == 10000, "fallback")
        ready(s, start)
        emit(s, TRIP)
        emit(s, RESET)
        emit(s, DETACH)
        emit(s, ATTACH, cable_ma=3000)
        verify(s.phase == INHIBITED, "reconnect must not clear protection")
        emit(s, RELEASE)
        emit(s, CAPS, source=low)
        ready(s, fixed5)
        emit(s, EXPIRE)
        emit(s, READY, BAD_PHASE)
        s = new(5000, 0)
        emit(s, REQUEST, BAD_POINT, pos=start)
        s = new()
        ready(s, start)
        emit(s, SAMPLE, BAD_METER, usb_mw=65001)
        s = new()
        ready(s, start)
        emit(s, SAMPLE, BAD_METER, usb_mw=1000, battery_mw=2000)
    for pt in points:
        if pt["mv"] in (5000, 12000):
            bad = dict(pt, ma=12000 if pt["mv"] == 5000 else 5000)
            emit(new(), REQUEST, BAD_POINT, pos=bad)
    s = new()
    ready(s, highest)
    emit(s, DETACH)
    emit(s, ATTACH, cable_ma=3000)
    emit(s, CAPS, STALE, aid=1, source=low)
    s = new()
    emit(s, REQUEST, GAP, seq=s.sequence + 2, pos=fixed5)
    s = new()
    emit(s, REQUEST, STALE, seq=s.sequence, pos=fixed5)
    s = new()
    ready(s, fixed5)
    verify(
        transmit(ct.byref(s), None) == BAD_EVENT and s.phase == FAULT and not s.observed_mw,
        "null event",
    )
    verify(transmit(None, None) == BAD_EVENT, "null state")
    # Full phase/event table, including transitions not exercised in a normal chronology.
    checkpoints = [State(), boot(), new()]

    def advance(old, kind, **args):
        new_state = State.from_buffer_copy(old)
        emit(new_state, kind, **args)
        return new_state

    checkpoints.append(advance(checkpoints[-1], REQUEST, pos=fixed5))
    checkpoints.append(advance(checkpoints[-1], ACCEPT))
    checkpoints.append(advance(checkpoints[-1], READY))
    checkpoints.append(advance(checkpoints[-1], TRIP))
    checkpoints.append(advance(checkpoints[-1], CAPS, expected=BAD_PHASE, source=src))
    for phase, point in enumerate(checkpoints):
        verify(phase == point.phase, "bad checkpoint")
        for kind in range(1, 14):
            s = State.from_buffer_copy(point)
            rc = OK
            if kind == ATTACH:
                if phase not in (OFF, FAULT):
                    rc = STALE
            elif phase in (OFF, FAULT):
                rc = STALE
            elif (
                (kind == CAPS and phase == INHIBITED)
                or (kind == REQUEST and phase not in (KNOWN, OBSERVED))
                or (kind in (ACCEPT, REJECT) and phase != PENDING)
                or (kind == READY and phase != ACCEPTED)
                or (kind == SAMPLE and phase != OBSERVED)
                or (kind == RELEASE and phase != INHIBITED)
            ):
                rc = BAD_PHASE
            emit(
                s,
                kind,
                rc,
                aid=point.attach_id + 1 if kind == ATTACH else max(point.attach_id, 1),
                cable_ma=5000,
                marker_5a=1,
                source=src if kind == CAPS else None,
                pos=fixed5 if kind == REQUEST else None,
            )
            tally["state_event_pairs"] += 1
    rng = random.Random(0x80512)
    for _ in range(768):
        words = src[:]
        i = rng.randrange(len(src))
        words[i] = "0x%08x" % (int(words[i], 16) ^ (1 << rng.randrange(32)))
        try:
            cp.offers(words)
        except ValueError:
            rc = BAD_SOURCE
        else:
            rc = OK
        emit(boot(), CAPS, rc, source=words)
        tally["mutated_offer_sets"] += 1
    return tally
