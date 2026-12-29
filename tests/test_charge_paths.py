from copy import deepcopy
from contextlib import redirect_stderr
from io import StringIO
import tempfile
import unittest
from pathlib import Path
from tools import charge_paths as cp
from tools import pps_audit as p


class Matrix(unittest.TestCase):
    def setUp(self):
        self.x = cp.load_matrix()

    def test_reference_ceiling_and_static_overlap(self):
        a = cp.report()
        self.assertEqual(a["profile_counts"], {"pps": 11, "pd_fixed": 7})
        self.assertEqual((a["marked_5a_points"], a["three_amp_points"]), (18, 12))
        shared = [x for x in a["host_profiles"] if x["static_shared_5v"]]
        self.assertEqual([(x["protocol"], x["contract_mw"]) for x in shared], [("pd_fixed", 10000)])
        self.assertFalse(a["twelve_volt_five_amp_supported_by_pd_pps"])
        self.assertFalse(a["hardware_control"])
        self.assertIsNone(a["verified_minimum"])
        self.assertFalse(a["device"]["at_least_one_repeated_positive_trace"])
        self.assertIsNone(a["device"]["verified_protocol"])

    def test_each_voltage_profile(self):
        rows = cp.matrix(self.x)
        for typ, expected in [
            ("pd_fixed", [15000, 27000, 36000, 45000, 65000]),
            ("pps", [16250, 29250, 39000, 48750, 65000]),
        ]:
            self.assertEqual(
                [
                    max(v["contract_mw"] for v in rows if v["mv"] == mv and v["protocol"] == typ)
                    for mv in [5000, 9000, 12000, 15000, 20000]
                ],
                expected,
            )
            self.assertTrue(
                all(v["measured_input_mw"] is None and v["verified_on_board"] is None for v in rows)
            )
            self.assertTrue(
                any(
                    v["test_3a"] and v["contract_mw"] == 60000 and v["protocol"] == typ
                    for v in rows
                )
            )

    def test_reject_model_and_mismatch(self):
        for k, v in [
            ("sku", "16+512"),
            ("board", "O81A"),
            ("model", "another"),
            ("port", "USB-A"),
            ("kind", "observation"),
            ("build", "26C91"),
            ("controller", "active"),
        ]:
            with self.subTest(k=k), self.assertRaises(ValueError):
                cp.matrix(dict(self.x, **{k: v}))

    def test_missing_or_duplicate_profiles(self):
        self.x["profiles"][-1] = self.x["profiles"][0]
        with self.assertRaises(ValueError):
            cp.matrix(self.x)
        self.x["profiles"].pop()
        with self.assertRaises(ValueError):
            cp.matrix(self.x)

    def test_bad_rdo_and_source_downgrades(self):
        for d in self.x["profiles"]:
            alt = "pd_fixed" if d["protocol"] == "pps" else "pps"
            for point in (
                dict(d, protocol=alt),
                dict(d, ma=12000),
                dict(d, mv=12000, ma=5000),
                dict(d, request_word="0xff000000"),
                dict(d, position=0),
            ):
                with self.assertRaises(ValueError):
                    cp.match(point, self.x["source_words"], 5000, True)
            if d["ma"] > 3000:
                for cable, marker in [(3000, False), (5000, False), (0, False), (5000, 1)]:
                    with self.assertRaises(ValueError):
                        cp.match(d, self.x["source_words"], cable, marker)

    def test_fixed_only_cannot_prove_pps(self):
        s = self.x["source_words"][:-1]
        for d in self.x["profiles"]:
            if d["protocol"] == "pd_fixed":
                self.assertGreater(cp.match(d, s, 5000, True), 0)
            else:
                with self.assertRaises(ValueError):
                    cp.match(d, s, 5000, True)

    def test_fixed_overlimit_and_flag_checks(self):
        offer = p.decode(0x64145)
        self.assertEqual(p.fixed_trace("0x50051545", offer, 5000, True, 65000), (5, 20000, 3250))
        for request in [
            "0x50051544",
            "0x50051546",
            "0x58051545",
            "0x54051545",
            "0x50000145",
            "0x500515450",
            "0x00051545",
        ]:
            with self.assertRaises(ValueError):
                p.fixed_trace(request, offer, 5000, True, 65000)
        for ma, mark, pdp in [
            (3000, False, 65000),
            (5000, False, 65000),
            (5000, True, 64000),
            (12000, True, 100000),
        ]:
            with self.assertRaises(ValueError):
                p.fixed_trace("0x50051545", offer, ma, mark, pdp)

    def test_non_fixed_pps_test_point(self):
        extra = dict(protocol="pps", mv=11000, ma=3000, request_word="0x60044c3c", position=6)
        self.assertEqual(cp.match(extra, self.x["source_words"], 3000, False), 33000)
        with self.assertRaises(ValueError):
            cp.match(dict(extra, mv=11010), self.x["source_words"], 3000, False)

    def test_caps_reject_unrelated_source(self):
        for point in ["0x000641f4", "0xffffffff", "0xc1a42264", "0x000190c8"]:
            x = deepcopy(self.x)
            x["source_words"][4] = point
            with self.assertRaises(ValueError):
                cp.matrix(x)


class Rollup(unittest.TestCase):
    def setUp(self):
        self.five, self.fixed60, self.fixed65, self.pps60, self.pps65 = cp.synthetic_records()

    def test_two_paths_are_independent(self):
        a = cp.summarize([self.pps65, self.fixed65])
        self.assertFalse(a["at_least_one_repeated_positive_trace"])
        self.assertFalse(a["at_least_one_repeated_65w_point"])
        b = cp.summarize([self.fixed60, self.fixed65])
        self.assertTrue(b["at_least_one_repeated_positive_trace"])
        self.assertFalse(b["at_least_one_repeated_65w_point"])
        self.assertIsNone(b["board_compatible"])
        self.assertIsNone(b["measured_65w"])

    def test_real_record_metadata_is_not_approval(self):
        d = deepcopy(self.pps65)
        rows = [self.pps65, d]
        for i, row in enumerate(rows, 1):
            row["kind"] = row["energy"]["kind"] = "observation"
            run = row["energy"]["runs"][0]
            for rec in (row["trace"], run):
                rec.update(
                    capture_id=f"obs-{i:03}",
                    at_utc=f"2026-12-29T02:0{i}:00Z",
                    firmware_sha256="ba" * 32,
                    log_sha256=("e" + str(i)) * 32,
                )
            for interval in run["intervals"]:
                interval["capture_id"] = run["capture_id"]
            row["trace"]["energy_sha256"] = p.energy_digest(row["energy"])
        report = cp.summarize(rows)
        self.assertTrue(report["at_least_one_repeated_65w_point"])
        self.assertIn("manual_evidence_review", report["blocked"])
        self.assertFalse(report["device_verified"])
        self.assertIsNone(report["measured_65w"])
        with self.assertRaisesRegex(ValueError, "mixed_evidence"):
            cp.summarize([d, self.five])
        for entry, expected, new in [
            ("log_sha256", "duplicate_log", "e1" * 32),
            ("firmware_sha256", "mixed_evidence", "ca" * 32),
        ]:
            tmp = deepcopy(d)
            tmp["energy"]["runs"][0][entry] = tmp["trace"][entry] = new
            tmp["trace"]["energy_sha256"] = p.energy_digest(tmp["energy"])
            with self.assertRaisesRegex(ValueError, expected):
                cp.summarize([self.pps65, tmp])

    def test_duplicate_same_capture(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            cp.summarize([self.fixed65, self.fixed65])

    def test_no_input_or_net_discharge_does_not_pass(self):
        for missing in [False, True]:
            s = deepcopy(self.fixed65)
            for interval in s["energy"]["runs"][0]["intervals"]:
                interval.update(battery_mW=-50, battery_direction="discharge")
                if missing:
                    interval["usb_input_mW"] = 0
            s["trace"]["energy_sha256"] = p.energy_digest(s["energy"])
            a = cp.summarize([self.five, s])
            self.assertEqual(a["protocols"]["pd_fixed"]["positive"], 1)
            self.assertFalse(a["at_least_one_repeated_positive_trace"])

    def test_not_only_nameplate(self):
        for rec in cp.synthetic_records():
            a = p.review(rec)
            self.assertIsNone(a["verified_65w_pd"])
            self.assertIsNone(a["verified_65w_pps"])
            self.assertIsNone(a["verified_compatible_protocol"])
            self.assertNotEqual(a["record"]["mean_usb_w"] * 1000, a["record"]["reported_limit_mw"])

    def test_invalid_replaces_private_summary(self):
        with tempfile.TemporaryDirectory() as path, redirect_stderr(StringIO()):
            f = Path(path)
            good = cp.FIXTURES / "synthetic-fixed-65.json"
            self.assertEqual(cp.run([good], f), 0)
            self.assertEqual(cp.run([good, good], f), 2)
            self.assertNotIn("sample_traces", p.parse_json(p.read_bytes(f / "records.json")))
