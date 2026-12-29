from copy import deepcopy
from pathlib import Path
import unittest

from tools import pd_capture as pd
from tools import charge_paths as cp
from tools import pps_audit as power


class PacketReview(unittest.TestCase):
    def setUp(self):
        self.fixture = pd.parse_json(pd.read_bytes(pd.SOURCE))
        self.b = bytes.fromhex(self.fixture["cases"][-1]["trace_hex"])

    def parse(self, blob):
        return pd.parse_bytes(blob, 5000, True, 65000)

    def test_complete_profiles(self):
        report = pd.inspect(self.fixture)
        self.assertEqual(len(report["exchanges"]), 18)
        self.assertFalse(report["device_verified"])
        self.assertIsNone(report["active_contract"])
        self.assertEqual(report["packets_transmitted"], 0)

    def test_every_truncation(self):
        for case in self.fixture["cases"]:
            raw = bytes.fromhex(case["trace_hex"])
            for i in range(len(raw)):
                with self.assertRaises(ValueError):
                    self.parse(raw[:i])

    def test_retransmission_only_when_exact(self):
        b = self.b
        for a, z in [(0, 28), (28, 36), (36, 40), (40, 44)]:
            extra = b[:z] + b[a:]
            self.assertEqual(self.parse(extra)["duplicates"], 1)
            corrupt = bytearray(extra)
            corrupt[z + 2] ^= 1
            with self.assertRaises(ValueError):
                self.parse(bytes(corrupt))

    def test_sop_count_and_direction(self):
        for offset, mask in [
            (0, 1),
            (1, 1),
            (3, 0x80),
            (3, 0x10),
            (3, 1),
            (31, 1),
            (39, 1),
            (43, 1),
            (30, 3),
        ]:
            changed = bytearray(self.b)
            changed[offset] ^= mask
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                self.parse(bytes(changed))

    def test_ids_wrap_and_no_reordering(self):
        b = self.b
        self.assertEqual(self.parse(b)["unique_events"], 4)
        for x in [
            b[:36] + b[40:] + b[36:40],
            b[:36] + b[40:],
            b + b,
            b + b[-4:] * 9,
            b[:39] + bytes([b[39] ^ 2]) + b[40:],
        ]:
            with self.assertRaises(ValueError):
                self.parse(x)

    def test_cable_guard(self):
        self.assertEqual(self.parse(self.b)["nominal_mw"], 65000)
        for args in [(3000, False, 65000), (5000, False, 65000), (5000, True, 60000)]:
            with self.assertRaises(ValueError):
                pd.parse_bytes(self.b, *args)

    def test_pd2_fixed_versus_pps(self):
        d = cp.synthetic_records()[0]
        a = bytearray.fromhex(d["trace"]["sop_hex"])
        b = bytearray(self.b)
        for buf in (a, b):
            i = 0
            while i < len(buf):
                buf[i + 2] = (buf[i + 2] & 63) | 64
                i += buf[i] + 1
        self.assertEqual(self.parse(bytes(a))["protocol"], "pd_fixed")
        with self.assertRaisesRegex(ValueError, "pd2_apdo"):
            self.parse(bytes(b))

    def test_reject_incorrect_declaration(self):
        self.fixture["cases"][1]["ma"] = 5000
        with self.assertRaisesRegex(ValueError, "declaration"):
            pd.inspect(self.fixture)

    def test_schedule_bound_to_same_sop_transaction(self):
        low, _, a, _, b = cp.synthetic_records()
        a["trace"]["sop_hex"] = b["trace"]["sop_hex"]
        with self.assertRaisesRegex(ValueError, "saved_trace_disagreement"):
            power.review(a)
        self.assertTrue(power.review(low)["record"]["sop_checked"])

    def test_missing_raw_data_is_inconclusive(self):
        a, b = cp.synthetic_records()[:2]
        del a["trace"]["sop_hex"]
        self.assertIn("normalized_packets_missing", power.review(a)["blocked"])
        r = cp.summarize([a, b])
        self.assertFalse(r["at_least_one_repeated_positive_trace"])
        self.assertFalse(r["device_verified"])

    def test_malformed_hex(self):
        for token in ["", None, True, "0000 ", "0x0000", "feed3", "0" * 770]:
            with self.assertRaises(ValueError):
                pd.from_hex(token, 5000, True, 65000)

    def test_duplicate_reports_do_not_prove_independent_samples(self):
        s = cp.synthetic_records()
        a = deepcopy(s[1])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            cp.summarize([a, s[1]])
