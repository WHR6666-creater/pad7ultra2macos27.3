"""Independent power-role evidence is bound to a saved connection, never a device."""
import json
import unittest
from tools.bringup import direction as d


class DirectionTests(unittest.TestCase):
    def setUp(self):
        self.raw = (d.session.FIX / "synthetic.json").read_bytes()
        self.record = d.fixture(self.raw)

    def result(self, **overrides):
        self.record["rows"][0].update(overrides)
        return d.review(self.raw, self.record)

    def test_direction_independent_from_power(self):
        out = self.result()
        self.assertEqual(out["candidates"], 6)
        self.assertIsNone(out["verified_compatible_protocol"])
        self.assertIsNone(out["verified_65w_pps"])
        self.assertIsNone(out["verified_65w_pd"])
        self.assertFalse(out["device_verified"])

    def test_dp_does_not_decide_direction(self):
        for active in (None, False, True):
            self.assertEqual(self.result(dp_mode=active)["candidates"], 6)

    def test_boost_indication(self):
        for key, val in {"boost_active": True, "boost_gpio": True, "pd_flags": 8, "charger_status": 2,
                         "cc_status": 2, "power_role": "source", "meter_flow": "out_of_tablet"}.items():
            self.record = d.fixture(self.raw)
            out = self.result(**{key: val})
            self.assertEqual(out["candidates"], 0, key)
            self.assertTrue(all(x["battery_net_positive"] is None for x in out["contracts"]))

    def test_controller_validity(self):
        self.assertFalse(d.sourcing(False, False, False, False, 2, 0, 2))
        self.assertTrue(d.sourcing(False, False, False, True, 0, 0, 0))
        self.assertTrue(d.sourcing(True, False, False, False, 2, 0, 0))
        self.assertTrue(d.sourcing(False, True, False, False, 0, 0, 8))

    def test_both_cc_pins(self):
        for val in range(256):
            expected = not (val & 16) and ((val%4 == 2) or ((val//4) % 4 == 2))
            self.assertEqual(d.sourcing(True, True, False, False, 0, 0, val), expected)

    def test_unknown_direction(self):
        for name in ("controller_valid", "pd_initialized", "boost_active", "boost_gpio", "cc_status",
                     "pd_flags", "charger_status"):
            self.record = d.fixture(self.raw)
            answer = self.result(**{name: None})
            self.assertEqual(answer["contracts"][0]["verdict"], "insufficient")
            self.assertEqual(answer["candidates"], 5)
        self.assertEqual(self.result(power_role="unknown")["candidates"], 5)

    def test_failure_invalidates_current_and_later_contracts(self):
        self.record["rows"][5]["meter_flow"] = "out_of_tablet"
        out = self.result()
        self.assertEqual(out["candidates"], 2)
        self.assertEqual(out["contracts"][2]["verdict"], "reverse_supply_or_role_conflict")
        self.assertEqual(out["contracts"][3]["verdict"], "new_attachment_required")

    def test_role_conflict_overrides_incomplete(self):
        out = self.result(controller_valid=None, power_role="source")
        self.assertEqual(out["candidates"], 0)

    def test_idle_not_positive(self):
        out = self.result(meter_flow="idle")
        self.assertEqual(out["contracts"][0]["verdict"], "no_positive_input")

    def test_record_count(self):
        self.record["rows"].pop()
        with self.assertRaises(ValueError):
            self.result()

    def test_stale_generation(self):
        self.record["rows"][0] = dict(self.record["rows"][-2])
        with self.assertRaises(ValueError):
            self.result()

    def test_capture_binding(self):
        self.record["session_sha256"] = "f" * 64
        with self.assertRaises(ValueError):
            self.result()

    def test_corrupt_intervals(self):
        for key in d.LINK:
            self.record = d.fixture(self.raw)
            event = self.record["rows"][0]
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.result(**{key: "x" if type(event[key]) is str else event[key]+1})

    def test_generation_one_is_not_true(self):
        with self.assertRaises(ValueError):
            self.result(generation=True)

    def test_sample_shape(self):
        for key, val in {"cc_status": 256, "charger_status": -1, "pd_flags": 2**32, "boost_gpio": 1,
                         "meter_flow": False, "power_role": "host", "extra": []}.items():
            self.record = d.fixture(self.raw)
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.result(**{key: val})

    def test_no_synthetic_upgrade(self):
        self.record["kind"] = "observation"
        with self.assertRaises(ValueError):
            self.result()

    def test_blank_evidence(self):
        with self.assertRaises(ValueError):
            d.review((d.session.FIX/"blank.json").read_bytes(), self.record)

    def test_saved_summary(self):
        data = d.examples()
        self.assertEqual(data["predicate_vectors"], 16384)
        self.assertEqual(data["positive_indications"], 15016)
        self.assertEqual(data, json.loads(d.REPORT.read_bytes()))
        self.assertIsNone(data["verified_compatible_protocol"])
