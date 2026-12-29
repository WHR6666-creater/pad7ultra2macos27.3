"""Differential tests for the cover RX68 prototype. Imported by input_native.py."""
from collections import Counter
import ctypes as ct
import struct

if __package__:
    from . import input_pogo
else:
    import input_pogo

U32 = ct.c_uint32
U8 = ct.c_uint8


class Finger(ct.Structure):
    _fields_ = [(name, U32) for name in ("id", "x", "y", "pressure")]


class Native(ct.Structure):
    _fields_ = [("linked", U32), ("covered", U32), ("modifiers", U32), ("keys", U32 * 6),
                ("consumer", U32 * 2), ("mouse_buttons", U32), ("pad_buttons", U32),
                ("contacts", U32), ("fingers", Finger * 3), ("motion", ct.c_int32 * 3)]

    def snapshot(self):
        return input_pogo.State(self.linked, self.covered, self.modifiers, tuple(self.keys),
                                tuple(self.consumer), self.mouse_buttons, self.pad_buttons,
                                tuple((f.id, f.x, f.y, f.pressure)
                                      for f in self.fingers[:self.contacts]),
                                tuple(self.motion))


def cases(lib, rng):
    lib.jh_pogo_drop.argtypes = (ct.POINTER(Native),)
    lib.jh_pogo_drop.restype = None
    lib.jh_pogo_frame.argtypes = (ct.POINTER(Native), U32, ct.POINTER(U8), U32)
    current = Native()
    oracle = input_pogo.Cover()
    tally = Counter()
    header = b"\xd7\x00\x4a"
    attach = b"\x22\x31\x38\x80\xa2\x04\x00\x00\x00\x03" + bytes(6)
    detach = attach[:9] + bytes(7)
    covered = b"\x22\x31\x38\x80\xa4\x03\x00\x00\x01" + bytes(7)
    opened = covered[:8] + bytes(8)
    for step in range(1024):
        keyboard = bytes([5, rng.randrange(256), 0, *rng.sample(range(4, 90), 6)])
        mouse = struct.pack("<BBhhh", 2, rng.randrange(32),
                            *[rng.randint(-32768, 32767) for _ in range(3)])
        media = struct.pack("<BHH", 6, rng.randrange(256), rng.randrange(256))
        pad = bytearray(27)
        pad[0], pad[1], pad[26] = 25, rng.randrange(4), rng.randrange(4)
        for i in range(pad[26]):
            struct.pack_into("<BBHHH", pad, 2 + 8 * i, rng.randrange(8), i, rng.randrange(256),
                             rng.randrange(3684), rng.randrange(2176))
        bodies = [attach, keyboard, media, mouse, pad, detach, covered, opened + attach,
                  keyboard + media + mouse + pad, attach + keyboard + pad, keyboard + detach]
        payload = bytearray(header + rng.choice(bodies)).ljust(68, b"\0")
        op = rng.randrange(12)
        event = "rx_open"
        if op == 1:
            payload[rng.randrange(68)] ^= rng.randrange(1, 256)
        if op == 2:
            payload = payload[:rng.randrange(68)]
        if op == 3:
            event = "closed"
        if op == 4:
            event = "transport_error"
        data = (U8 * len(payload)).from_buffer_copy(payload)
        expected = oracle.step(bytes(payload), event=event)
        if event == "transport_error":
            lib.jh_pogo_drop(current)
            code = 2
        else:
            code = lib.jh_pogo_frame(current, int(event == "rx_open"), data, len(payload))
        if current.snapshot() != oracle.state or ("active", "malformed", "inactive")[code] != expected["status"]:
            raise AssertionError(f"cover state mismatch at {step}")
        tally[expected["status"]] += 1
    return dict(tally)
