import unittest
from tools import charge_coverage as cc
from tools import o80_power as source


class Coverage(unittest.TestCase):
    def test_envelope(self):
        result = cc.sweep()
        self.assertEqual(result["comparisons"], 352400)
        self.assertIsNone(result["actual_pdp_mw"])
        self.assertEqual(result["hardware_commands"], 0)
        labels = result["assumptions"]
        for v in labels.values():
            self.assertEqual(v["within_test_envelope"] + v["blocked"], 88100)
        self.assertGreater(
            labels["marked_five_amp"]["within_test_envelope"],
            labels["missing_marker"]["within_test_envelope"],
        )
        self.assertEqual(labels["unknown_cable"]["within_test_envelope"], 0)

    def test_twelve_volt_boundary(self):
        self.assertTrue(cc.oracle(12000, 3250, 5000, True, 65000))
        self.assertFalse(cc.oracle(12000, 3300, 5000, True, 65000))
        self.assertFalse(cc.oracle(12000, 5000, 5000, True, 65000))
        self.assertFalse(cc.oracle(5000, 12000, 5000, True, 65000))

    def test_top_end_power_limited(self):
        self.assertTrue(cc.oracle(20000, 3250, 5000, True, 65000))
        self.assertFalse(cc.oracle(20020, 3250, 5000, True, 65000))
        self.assertTrue(cc.oracle(21000, 3050, 5000, True, 65000))
        self.assertFalse(cc.oracle(21000, 3100, 5000, True, 65000))
        self.assertTrue(cc.oracle(20000, 3000, 3000, False, 60000))
        self.assertFalse(cc.oracle(20020, 3000, 3000, False, 60000))

    def test_guard_from_separate_source(self):
        board = {"default_sink_fixed_mv": 5000, "default_sink_fixed_ma": 2000}
        text = """#define O1BATT_MAX_SAFE_ICL_MA 3000U
#define O1BATT_MAX_SAFE_PDO_MV 5500U
if (supply_type != 0U) continue;
if (mv < 4500U || mv > O1BATT_MAX_SAFE_PDO_MV) continue;"""
        result = source.compatibility(board, text)
        self.assertEqual(result["common_mw"], 10000)
        self.assertFalse(result["can_assert_device_compatibility"])
        with self.assertRaises(ValueError):
            source.compatibility(board, text.replace("5500U", "20000U"))
        with self.assertRaises(ValueError):
            source.compatibility(dict(board, default_sink_fixed_mv=12000), text)
