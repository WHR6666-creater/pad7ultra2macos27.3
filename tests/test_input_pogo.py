import json
from pathlib import Path
import struct
import unittest

from tools.input_pogo import Cover, State, replay


def frame(*parts):
    return (b"\x57\x00\x39" + b"".join(parts)).ljust(68, b"\0")


def status(v=3, *, cover=False):
    sub = bytearray(16)
    sub[:6] = bytes((0x22, 0x31, 0x38, 0x80, 0xa4 if cover else 0xa2, 3 if cover else 4))
    sub[8 if cover else 9] = v
    return bytes(sub)


def keys(*codes, mods=0):
    return bytes((5, mods, 0, *codes)).ljust(9, b"\0")


def pad(*slots, mask=0):
    sub = bytes((0x19, mask)) + b"".join(struct.pack("<BBHHH", *slot) for slot in slots)
    return sub.ljust(26, b"\0") + bytes((len(slots),))


class CoverTests(unittest.TestCase):
    def setUp(self):
        self.cover = Cover()

    def rx(self, *parts):
        return self.cover.step(frame(*parts), event="rx_open")

    def test_requires_positive_attach(self):
        self.assertEqual(self.rx(keys(4))["status"], "inactive")
        self.assertEqual(self.rx(status(1), keys(5))["events"], [])
        self.assertEqual(self.rx(status(), keys(6))["events"], [{"kind": "key", "code": 6, "phase": "down"}])
        self.assertEqual(self.rx(status(0x43))["events"][0]["phase"], "up")
        self.assertFalse(self.cover.state.linked)

    def test_chord_and_repeat(self):
        first = self.rx(status(), keys(4, 5, mods=2))
        self.assertEqual(len(first["events"]), 3)
        self.assertEqual(self.rx(keys(5, 4, mods=2))["events"], [])
        self.assertEqual(self.rx(keys(5, mods=2))["events"], [{"kind": "key", "code": 4, "phase": "up"}])
        self.assertEqual(len(self.rx(keys())["events"]), 2)

    def test_mouse_and_media(self):
        mouse = struct.pack("<BBhhh", 2, 1, -32768, 32767, -1)
        media = struct.pack("<BHH", 6, 0xe9, 0xea)
        events = self.rx(status(), mouse, media)["events"]
        self.assertEqual(len(events), 4)
        self.assertEqual(events[-1], {"kind": "relative", "dx": -32768, "dy": 32767, "wheel": -1})
        self.assertEqual(self.rx(keys())["events"], [])
        self.assertEqual(len(self.rx(status(0))["events"]), 3)

    def test_pad_lifts_invalid_contact(self):
        self.rx(status(), pad((7, 3, 600, 3683, 2175), (5, 9, 400, 200, 100)))
        output = self.rx(pad((3, 3, 600, 3683, 2175), (5, 9, 400, 200, 101)))
        self.assertEqual(output["events"][0], {"kind": "pad", "id": 3, "phase": "up"})
        self.assertEqual(output["events"][1]["phase"], "move")
        self.assertEqual(self.rx(pad())["events"][0]["phase"], "up")

    def test_disconnect_flushes_and_quarantines(self):
        for event in ("transport_error", "closed", "sleep", "disconnect", "unknown_posture"):
            self.rx(status(), keys(4, mods=1), pad((7, 3, 33, 42, 42), mask=2))
            out = self.cover.step(event=event)
            self.assertEqual([e["phase"] for e in out["events"]], ["up"] * 4)
            self.assertEqual(self.cover.step(event=event)["events"], [])
            self.assertFalse(self.rx(keys(6))["linked"])

    def test_detach_same_batch_suppresses_new_keys(self):
        self.rx(status(), keys(4))
        report = self.rx(keys(9), status(0))
        self.assertFalse(report["linked"])
        self.assertEqual(report["events"], [{"kind": "key", "code": 4, "phase": "up"}])

    def test_vendor_holster_blocks(self):
        self.rx(status(), keys(10))
        out = self.rx(status(1, cover=True))
        self.assertEqual(out["events"][0]["phase"], "up")
        self.assertFalse(self.rx(status(), keys(5))["linked"])
        self.assertTrue(self.rx(status(0, cover=True), status(), keys(5))["linked"])

    def test_truncation_no_partial_commit(self):
        complete = frame(status(), keys(4))
        for n in range(68):
            self.rx(status(), keys(9))
            result = self.cover.step(complete[:n], event="rx_open")
            self.assertEqual(result["status"], "malformed")
            self.assertEqual(result["events"], [{"kind": "key", "code": 9, "phase": "up"}])
            self.assertEqual(self.cover.state, State())

    def test_malformed_subset(self):
        for bad in (keys(4, 4), keys(1), keys(0xe0), keys(5) * 2, b"\x00\x99", b"\x24",
                    pad((7, 3, 99, 3684, 0)), pad((7, 2, 0, 2, 1), (7, 2, 0, 1, 1)),
                    status(255, cover=True), struct.pack("<BHH", 6, 2, 2)):
            self.assertEqual(self.rx(status(), bad)["status"], "malformed")

    def test_synthetic_only(self):
        obj = json.loads((Path(__file__).resolve().parents[1] /
                          "fixtures/input/pogo-synthetic.json").read_text(encoding="utf-8"))
        self.assertEqual(replay(obj)["status"], "evaluated")
        for key, value in [("kind", "capture"), ("board", "O81A"), ("device", "violin")]:
            with self.assertRaises(ValueError):
                replay({**obj, key: value})


if __name__ == "__main__":
    unittest.main()
