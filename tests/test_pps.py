import copy
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tools import pps_audit as p


class Protocol(unittest.TestCase):
    def test_fixed_pd_65_is_not_pps(self):
        self.assertEqual(p.decode(0x00064145), (1, 20000, 20000, 3250, 0))
        self.assertEqual(p.compare(0x00064145, 5000, 1, 65000, 20000, 3250), p.NOT_PPS)

    def test_pps_and_power_limited(self):
        self.assertEqual(p.decode(0xC1A42241), (2, 3400, 21000, 3250, 0))
        self.assertEqual(p.decode(0xC9A42241), (2, 3400, 21000, 3250, 1))
        self.assertEqual(p.compare(0xC9A42241, 5000, 1, 0, 20000, 3250), p.PDP_UNKNOWN)
        self.assertEqual(p.compare(0xC9A42241, 5000, 1, 65000, 21000, 3250), p.PDP_LIMIT)
        self.assertEqual(p.compare(0xC9A42241, 5000, 1, 65000, 20000, 3250), 0)

    def test_reject_reserved_and_bad_ranges(self):
        for w in [
            -1,
            True,
            0x100000000,
            1.0,
            0,
            0xC1A42041,
            0xC1A42265,
            0xC1A42200,
            0xC1A4D341,
            0xC1A62241,
            0xC1A422C1,
            0xC1A52241,
            0xC3A42241,
            0xC5A42241,
        ]:
            with self.subTest(w=w), self.assertRaises(ValueError):
                p.decode(w)

    def test_other_supply_types(self):
        for w in [0x40000000, 0x80000000, 0xD1A42241, 0xE1A42241, 0xF1A42241]:
            self.assertIsNone(p.decode(w))
            self.assertEqual(p.compare(w, 5000, 1, 65000, 20000, 3250), p.NOT_PPS)

    def test_point_resolution(self):
        for v, i in [
            (20001, 3250),
            (19990, 3250),
            (20000, 3249),
            (20000, 0),
            (0, 100),
            (True, 0),
            (22000, 5000),
        ]:
            with self.subTest(mv=v, ma=i), self.assertRaises(ValueError):
                p.compare(0xC1A42241, 5000, 1, 0, v, i)
        self.assertEqual(p.compare(0xC1A42241, 5000, 1, 0, 19980, 3250), 0)
        self.assertEqual(p.compare(0xC1A42241, 5000, 1, 0, 20000, 3300), p.POINT)
        self.assertEqual(p.compare(0xC1A42241, 5000, 1, 0, 3380, 3000), p.POINT)

    def test_identity_and_3a(self):
        w = 0xC1A42241
        self.assertEqual(p.compare(w, 0, 0, 0, 20000, 3250), p.CABLE_UNKNOWN | p.MARKER_MISSING)
        self.assertEqual(p.compare(w, 3000, 0, 0, 20000, 3250), p.CABLE_LIMIT | p.MARKER_MISSING)
        self.assertEqual(p.compare(w, 5000, 0, 0, 20000, 3250), p.MARKER_MISSING)
        self.assertEqual(p.compare(w, 3000, 0, 0, 20000, 3000), 0)
        for a, b in [(3000, 1), (5000, True), (5000, 2), (3250, 0), (0, 1)]:
            with self.assertRaises(ValueError):
                p.compare(w, a, b, 0, 20000, 3250)


class Evidence(unittest.TestCase):
    def setUp(self):
        self.doc = p.parse_json((p.DEFAULT.parent / "synthetic-pps.json").read_bytes())
        self.empty = p.parse_json(p.DEFAULT.read_bytes())

    def reject(self, d):
        with self.assertRaises(ValueError):
            p.review(d)

    def test_public_adapter_not_a_device(self):
        a = p.review(self.empty)
        self.assertIsNone(a["record"])
        self.assertFalse(a["device_verified"])
        self.assertIsNone(a["verified_65w_pps"])
        b = a["public_source"]
        self.assertEqual(b["at_20v_3a_mw"], 60000)
        self.assertEqual(b["at_20v_marked_5a_mw"], 65000)
        self.assertEqual(b["rectangle_ceiling_mw"], 68250)
        self.assertFalse(b["meets_100w_pps"])
        self.assertTrue(b["matches_65w_pps_coordinates"])
        for k in [
            "power_limited_bit",
            "pdp_mw",
            "board_compatible",
            "cable_5a_verified",
            "negotiated_mw",
            "usb_input_mw",
            "battery_mw",
        ]:
            self.assertIsNone(b[k])

    def test_no_synthetic_promotion(self):
        a = p.review(self.doc)
        self.assertEqual(a["status"], "blocked")
        self.assertFalse(a["device_verified"])
        self.assertTrue(a["record"]["matches_target_point"])
        self.assertEqual(a["record"]["reported_limit_mw"], 65000)
        self.assertLess(a["record"]["mean_usb_w"], 65)
        self.assertLess(a["record"]["mean_battery_in_w"], a["record"]["mean_usb_w"])
        self.assertIsNone(a["record"]["verified_input_at_65w"])
        self.assertIsNone(a["verified_65w_pps"])
        self.doc["kind"] = "observation"
        self.reject(self.doc)

    def test_no_change_of_reference(self):
        for name, fields in [
            (
                "goal",
                {
                    "model": "HW-200500C00",
                    "port": "USB-A",
                    "protocol": "pd_fixed",
                    "nominal_mw": 100000,
                    "nominal_mv": 20000.0,
                },
            ),
            ("publication", {"max_ma": 5000, "source": "uncited", "pps_power_limited": False}),
        ]:
            for k, v in fields.items():
                d = copy.deepcopy(self.doc)
                d[name][k] = v
                self.reject(d)

    def test_split_contract_or_wrong_capture(self):
        for k, v in {
            "capture_id": "sim-929",
            "log_sha256": "a" * 64,
            "firmware_sha256": "b" * 64,
            "event_sequence": {"source_caps": 0, "request": 2, "accept": 3, "ps_rdy": 3},
            "selected_index_1based": 2,
            "stable_contract_entire_run": False,
            "marker_5a": 1,
            "observed_ma": 5000,
            "cable_ma": 3000,
            "pdp_mw": 60000,
        }.items():
            d = copy.deepcopy(self.doc)
            d["trace"][k] = v
            self.reject(d)

    def test_bad_or_mixed_capabilities(self):
        base = "0x0001912c"
        for words in [
            [base] * 8,
            ["0x00064145", base, "0xc1a42241"],
            [base, base, "0xc1a42264"],
            [base, "0xc1a42241", "0xc0dc223c"],
            [base, base, "0xc9a42241"],
            [base, "0x00064145", "0xc1a42241_"],
            [base],
            [],
            None,
        ]:
            d = copy.deepcopy(self.doc)
            d["trace"].update(
                source_words=words, pdp_mw=0, selected_index_1based=3, request_word="0x3007d041"
            )
            self.reject(d)

    def test_reject_unrelated_records(self):
        for k, v in [
            ("protocol", "pd_fixed"),
            ("adapter", "huawei_100_a"),
            ("adapter", "xiaomi_120"),
            ("negotiated_limit_mW", 100000),
            ("negotiated_limit_mW", None),
        ]:
            d = copy.deepcopy(self.doc)
            d["energy"]["runs"][0][k] = v
            self.reject(d)
        for k, v in [("ProductBuildVersion", "26C5035r"), ("board", "O81A"), ("ram_sku_gb", 16)]:
            d = copy.deepcopy(self.doc)
            d["energy"]["target"][k] = v
            self.reject(d)

    def test_fallback_record(self):
        self.doc["trace"].update(
            cable_ma=3000, marker_5a=False, observed_ma=3000, request_word="0x6007d03c"
        )
        self.doc["energy"]["runs"][0]["negotiated_limit_mW"] = 60000
        self.doc["trace"]["energy_sha256"] = p.energy_digest(self.doc["energy"])
        # Lower labels on an unchanged 65 W packet trace must now be rejected.
        self.reject(self.doc)
        valid = p.parse_json((p.DEFAULT.parent / "synthetic-pps-60.json").read_bytes())
        a = p.review(valid)
        self.assertTrue(a["record"]["sop_checked"])
        self.assertFalse(a["record"]["matches_target_point"])
        self.assertEqual(a["record"]["reported_limit_mw"], 60000)

    def test_high_meter_is_flagged(self):
        self.doc["energy"]["runs"][0]["intervals"][0]["usb_input_mW"] = 66000
        self.doc["trace"]["energy_sha256"] = p.energy_digest(self.doc["energy"])
        a = p.review(self.doc)
        self.assertTrue(a["record"]["review_usb_above_contract"])
        self.assertFalse(a["record"]["contract_consistent"])
        self.assertIsNone(a["record"]["verified_input_at_65w"])

    def test_invalid_replaces_stale_output(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(StringIO()):
            out = Path(tmp)
            src = out / "sample.json"
            src.write_text(json.dumps(self.doc), encoding="utf8")
            self.assertEqual(p.run(src, out), 0)
            saved = (out / "pps.json").read_bytes()
            self.assertEqual(p.run(src, out), 0)
            self.assertEqual(saved, (out / "pps.json").read_bytes())
            src.write_text('{"schema":1,"schema":1}', encoding="utf8")
            self.assertEqual(p.run(src, out), 2)
            obj = p.parse_json((out / "pps.json").read_bytes())
            self.assertNotIn("record", obj)
            self.assertEqual(obj["error"], "json.duplicate")

    def test_energy_and_model_binding(self):
        for k, v in [
            ("adapter_model", "other"),
            ("port", "USB-A"),
            ("energy_sha256", "a" * 64),
            ("at_utc", "2026-12-28T22:33:09Z"),
        ]:
            d = copy.deepcopy(self.doc)
            d["trace"][k] = v
            self.reject(d)
        self.doc["energy"]["runs"][0]["intervals"][0]["usb_input_mW"] += 1
        with self.assertRaisesRegex(ValueError, "energy_binding"):
            p.review(self.doc)

    def test_impossible_meter_energy(self):
        for interval in self.doc["energy"]["runs"][0]["intervals"]:
            interval.update(usb_input_mW=1, battery_mW=65000, battery_direction="charge")
        self.doc["trace"]["energy_sha256"] = p.energy_digest(self.doc["energy"])
        result = p.review(self.doc)
        self.assertIn("battery_in_above_usb", result["blocked"])
        self.assertFalse(result["record"]["contract_consistent"])
        self.assertFalse(result["record"]["measurement_consistent"])
        self.assertIsNone(result["verified_65w_pps"])

    def test_raw_request_consistency(self):
        self.assertEqual(p.decode_saved_request("0x6007d041"), (6, 20000, 3250))
        for value in [
            "0x5007d041",
            "0x6007d03c",
            "0x6007d241",
            "0x6007d0c1",
            "0x6c07d041",
            "0x6007d141",
            "0x0007d041",
            "0xe007d041",
            "0x6007d0410",
            None,
            True,
        ]:
            d = copy.deepcopy(self.doc)
            d["trace"]["request_word"] = value
            self.reject(d)

    def test_unselected_pdo_also_validated(self):
        for value in ["0x000641f4", "0xffffffff", "0xc1a42264", "0x0001912c", "0x0003c12c"]:
            d = copy.deepcopy(self.doc)
            d["trace"]["source_words"][1] = value
            self.reject(d)
        self.doc["trace"]["source_words"].append("0xc1a42264")
        self.reject(self.doc)

    def test_observation_still_manual(self):
        d = copy.deepcopy(self.doc)
        d["kind"] = d["energy"]["kind"] = "observation"
        row = d["energy"]["runs"][0]
        for item in [d["trace"], row]:
            item.update(
                capture_id="obs-001",
                log_sha256="ad" * 32,
                firmware_sha256="bc" * 32,
                at_utc="2026-12-28T22:33:09Z",
            )
        for interval in row["intervals"]:
            interval["capture_id"] = "obs-001"
        d["trace"]["energy_sha256"] = p.energy_digest(d["energy"])
        v = p.review(d)
        self.assertIn("manual_review", v["blocked"])
        self.assertFalse(v["device_verified"])
        self.assertIsNone(v["verified_65w_pps"])
