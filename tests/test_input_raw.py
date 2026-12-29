import struct
import unittest

from tools.input_demo import demo, pack_frame, resting
from tools.input_raw import (LINUX, WOA, CELLS, baseline_of, decode_raw, replay_raw, residuals)


def fix_sums(data):
    struct.pack_into("<H", data, 14, sum(data[:14]))
    struct.pack_into("<I", data, len(data) - 4, sum(struct.unpack(f"<{len(data)//2 - 2}H", data[:-4])))
    return bytes(data)


class RawTests(unittest.TestCase):
    def test_frames_match_and_roll_over(self):
        a, b = (replay_raw(demo(source)) for source in (LINUX, WOA))
        self.assertEqual(a["batches"], b["batches"])
        self.assertEqual(a["matrix_offsets"], [186])
        self.assertEqual(b["matrix_offsets"], [198])
        self.assertFalse(a["frame_sum_checked"])
        self.assertTrue(b["frame_sum_checked"])
        self.assertEqual([frame["active"] for frame in a["batches"]], [0, 1, 2, 0])
        self.assertGreater(a["batches"][1]["events"][0]["y"], 1900)

    def test_tlv_discovery_no_fixed_offset(self):
        raw = resting()
        for lead in (4, 84, 112, 170, 222):
            data = pack_frame(WOA, 3, raw, lead)
            seq, pos, values = decode_raw(data, WOA)
            self.assertEqual((seq, pos, values), (3, lead + 28, tuple(raw)))

    def test_shape_source_and_corruption(self):
        for source in (LINUX, WOA):
            data = pack_frame(source, 5, resting())
            for bad in (data[:-1], data + b"\0\0", None, b"", bytes(len(data))):
                with self.assertRaises(ValueError):
                    decode_raw(bad, source)
            with self.assertRaises(ValueError):
                decode_raw(data, WOA if source == LINUX else LINUX)
            with self.assertRaises(ValueError):
                decode_raw(data, "auto")
        for i in (0, 1, 3, 10, 14, 22, 600, -1):
            data = bytearray(pack_frame(WOA, 5, resting()))
            data[i] ^= 1
            with self.assertRaises(ValueError):
                decode_raw(bytes(data), WOA)

    def test_malformed_tlv_with_valid_sums(self):
        for offset, value in ((16, 0), (16, 65535), (18, 10), (186, 7762), (188, 0)):
            data = bytearray(pack_frame(WOA, 3, resting()))
            struct.pack_into("<H", data, offset, value)
            with self.assertRaises(ValueError):
                decode_raw(fix_sums(data), WOA)
        for count in (0, 1, 3, 17):
            data = bytearray(pack_frame(WOA, 3, resting()))
            data[10] = count
            with self.assertRaises(ValueError):
                decode_raw(fix_sums(data), WOA)

    def test_physical_windows(self):
        raw = resting()
        for value in (0, -1, 2999, 25001, 32767):
            raw[3] = value
            with self.assertRaises(ValueError):
                decode_raw(pack_frame(WOA, 2, raw), WOA)
        with self.assertRaises(ValueError):
            decode_raw(pack_frame(LINUX, 0, [9800] * CELLS), LINUX)
        raw[3] = 20000
        with self.assertRaises(ValueError):
            residuals(raw, resting(), True)
        with self.assertRaises(ValueError):
            baseline_of([resting(), resting()])

    def test_invalid_metadata_or_sequence(self):
        for key, value in [("format", "unknown"), ("sensor", "NT36536"), ("device", "violin"),
                           ("grid", [76, 51]), ("axes", ""), ("quiet", []), ("frames", [None])]:
            with self.assertRaises(ValueError):
                replay_raw({**demo(WOA), key: value})
        obj = demo(WOA)
        obj["frames"][1]["data_b64"] = obj["frames"][0]["data_b64"]
        with self.assertRaisesRegex(ValueError, "wire_sequence_gap"):
            replay_raw(obj)
        for bad in ("?", "", 2, "A" * 12801):
            obj["frames"][1]["data_b64"] = bad
            with self.assertRaises(ValueError):
                replay_raw(obj)


if __name__ == "__main__":
    unittest.main()
