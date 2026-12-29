"""Offline synthetic cover keyboard RX68 validation. No connection to physical or OS input."""
from dataclasses import dataclass, replace
import struct

if __package__:
    from .gop import checked_cli
else:
    from gop import checked_cli


@dataclass(frozen=True)
class State:
    linked: int = 0
    covered: int = 0
    modifiers: int = 0
    keys: tuple = (0,) * 6
    consumer: tuple = (0, 0)
    mouse_buttons: int = 0
    pad_buttons: int = 0
    fingers: tuple = ()
    motion: tuple = (0, 0, 0)


def held(state):
    result = {("key", usage) for usage in state.keys if usage}
    result.update(("consumer", usage) for usage in state.consumer if usage)
    for kind, mask, count in [("modifier", state.modifiers, 8), ("mouse", state.mouse_buttons, 5),
                              ("pad_button", state.pad_buttons, 2)]:
        result.update((kind, i) for i in range(count) if mask & (1 << i))
    return result


def transitions(old, new):
    before, after = held(old), held(new)
    previous, current = ({p[0]: p[1:] for p in st.fingers} for st in (old, new))
    events = [{"kind": k, "code": v, "phase": "up"} for k, v in sorted(before - after)]
    events.extend({"kind": "pad", "id": i, "phase": "up"}
                  for i in sorted(previous.keys() - current.keys()))
    events.extend({"kind": k, "code": v, "phase": "down"} for k, v in sorted(after - before))
    for i, point in sorted(current.items()):
        if previous.get(i) != point:
            events.append({"kind": "pad", "id": i, "phase": "move" if i in previous else "down",
                           "x": point[0], "y": point[1], "pressure": point[2]})
    if any(new.motion):
        events.append({"kind": "relative", "dx": new.motion[0],
                       "dy": new.motion[1], "wheel": new.motion[2]})
    return events


def _pad(packet):
    if packet[1] > 3 or packet[26] > 3:
        raise ValueError("count_or_buttons")
    contacts = {}
    for flags, key, pressure, x, y in struct.iter_unpack("<BBHHH", packet[2:26]):
        if flags & 5 != 5:
            continue
        if key in contacts or x > 3683 or y > 2175:
            raise ValueError("id_or_geometry")
        contacts[key] = (key, x, y, pressure)
    if len(contacts) > packet[26]:
        raise ValueError("contact_count")
    return tuple(contacts.values())


def decode(old, frame):
    if (not isinstance(frame, bytes) or len(frame) != 68 or frame[0] not in (0x57, 0xD7)
            or frame[2] not in (0x39, 0x4a, 0x5b, 0x6c)):
        raise ValueError("header")
    sizes = {2: 8, 5: 9, 6: 5, 0x19: 27, 0x22: 16, 0x23: 32}
    pos, seen, muted = 3, set(), False
    new = replace(old, motion=(0, 0, 0))
    while pos < len(frame) and frame[pos] != 0:
        kind = frame[pos]
        if kind not in sizes or pos + sizes[kind] > len(frame):
            raise ValueError("subpacket")
        p = frame[pos:pos + sizes[kind]]
        pos += len(p)
        if kind in (0x22, 0x23):
            if p[2:4] != b"\x38\x80" or p[4] in seen:
                raise ValueError("vendor_routing")
            seen.add(p[4])
            if p[4] == 0xA2 and p[5] == 4:
                new = replace(new, linked=int(p[9] & 0x43 == 3))
                muted |= not new.linked
            elif p[4] == 0xA4 and p[5] == 3 and p[8] in (0, 1):
                new = replace(new, covered=p[8])
                muted |= bool(new.covered)
            else:
                raise ValueError("unsupported_status")
            continue
        if kind in seen:
            raise ValueError("repeated_state")
        seen.add(kind)
        muted |= not new.linked or bool(new.covered)
        if kind == 5:
            usages = [v for v in p[3:] if v]
            if p[2] or len(set(usages)) != len(usages) or any(not 4 <= v < 0xe0 for v in usages):
                raise ValueError("rollover_or_duplicate_key")
            new = replace(new, modifiers=p[1], keys=tuple(p[3:]))
        elif kind == 6:
            consumers = struct.unpack_from("<HH", p, 1)
            if consumers[0] and consumers[0] == consumers[1]:
                raise ValueError("consumer_duplicate")
            new = replace(new, consumer=consumers)
        elif kind == 2:
            if p[1] > 31:
                raise ValueError("mouse_buttons")
            new = replace(new, mouse_buttons=p[1], motion=struct.unpack_from("<hhh", p, 2))
        elif kind == 0x19:
            new = replace(new, pad_buttons=p[1], fingers=_pad(p))
    if any(frame[pos:]) or not seen:
        raise ValueError("padding_or_empty")
    if muted or not new.linked or new.covered:
        return State(covered=new.covered)
    return new


class Cover:
    def __init__(self):
        self.state = State()

    def step(self, frame=None, *, event):
        old, status = self.state, "active"
        if event == "rx_open":
            try:
                new = decode(old, frame)
            except ValueError:
                new, status = State(), "malformed"
            if not new.linked and status == "active":
                status = "inactive"
        elif event in ("closed", "sleep", "transport_error", "disconnect", "unknown_posture"):
            new, status = State(), "inactive"
        else:
            raise ValueError("event")
        self.state = new
        return {"status": status, "linked": bool(new.linked), "events": transitions(old, new)}


def replay(obj):
    if (not isinstance(obj, dict) or obj.get("kind") != "synthetic" or obj.get("board") != "O80"
            or obj.get("device") != "jinghu" or obj.get("format") != "wn8030-rx68-subset-v1"
            or not isinstance(obj.get("records"), list) or not obj["records"]):
        raise ValueError("synthetic_cover_identity")
    cover, results = Cover(), []
    for record in obj["records"]:
        if not isinstance(record, dict) or not isinstance(record.get("event"), str):
            raise ValueError("record")
        if record["event"] == "rx_open":
            payload = record.get("frame_hex")
            if not isinstance(payload, str) or len(payload) > 204:
                raise ValueError("frame_hex")
            try:
                frame = bytes.fromhex(payload)
            except ValueError as exc:
                raise ValueError("frame_hex") from exc
            results.append(cover.step(frame, event="rx_open"))
        else:
            results.append(cover.step(event=record["event"]))
    if any(item["status"] == "malformed" for item in results):
        return {"kind": "synthetic", "status": "blocked", "reason": "invalid_rx68",
                "device_verified": False}
    return {"status": "evaluated", "kind": "synthetic", "board": "O80",
            "format": obj["format"], "records": results, "device_verified": False,
            "darwin_hid_live": False}


if __name__ == "__main__":
    raise SystemExit(checked_cli(replay))
