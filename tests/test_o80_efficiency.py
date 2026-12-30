"""Host-only O1 power policy, evidence and matched-discharge regression cases."""
import copy
import json
from pathlib import Path
import unittest

from tools import acceptance, board, energy_audit as energy, energy_compare as pair
from tools import sleep_audit as sleep, variants
from tools.bringup import demand, efficiency, evidence, qualification

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    return json.loads((ROOT/"fixtures"/name).read_bytes())


def large(doc):
    doc["target"].update(ram_sku_gb=16, storage_sku_gb=1024)
    return doc


def rename(row, label):
    row["capture_id"] = label
    for s in row["intervals"]:
        s["capture_id"] = label
    return row


class DualSku(unittest.TestCase):
    def test_exact_pairs(self):
        for m in (0, 8, 12, 16, 24, 16.0, True):
            for s in (256, 512, 1024, 1024.0, "1024"):
                valid = type(m) is type(s) is int and (m, s) in ((12, 512), (16, 1024))
                self.assertEqual(variants.supported(m, s), valid)

    def test_board_primary(self):
        info = board.load(board.BOARD/"board.draft.json")
        self.assertTrue(board.validate(info))
        self.assertEqual((info["ram_sku_gb"], info["storage_sku_gb"]), (16, 1024))
        self.assertEqual(info["retail_profiles"], variants.profile_list())
        info["retail_profiles"][0]["hardware_verified"] = True
        with self.assertRaises(ValueError):
            board.validate(info)

    def test_16g_blank_reports(self):
        a = acceptance.validate(load("acceptance/o80-16.json"))
        e = energy.review(load("energy/o80-16.json"))
        s = sleep.review(load("sleep/o80-16.json"), load("energy/o80-16.json"))
        for doc, render in ((a, acceptance.render), (e, energy.render), (s, sleep.render)):
            self.assertEqual(doc["target"]["ram_sku_gb"], 16)
            self.assertIn("16 GB + 1 TB", render(doc))
            self.assertFalse(doc["device_verified"])
        self.assertIsNone(e["verified_runtime_h"])

    def test_16g_legacy_data_not_promoted(self):
        report = energy.review(large(load("energy/synthetic.json")))
        self.assertIsNone(report["verified_power_wall_w"])
        self.assertEqual(report["target"]["storage_sku_gb"], 1024)
        self.assertFalse(report["device_verified"])

    def test_identical_power_different_target(self):
        for key, val in (("ram_sku_gb", 12), ("storage_sku_gb", 512), ("ram_sku_gb", True),
                         ("storage_sku_gb", 1024.0), ("ProductBuildVersion", "26C91")):
            doc = load("energy/o80-16.json")
            doc["target"][key] = val
            with self.subTest(key=key), self.assertRaises(ValueError):
                energy.review(doc)

    def test_cross_sku_sleep(self):
        with self.assertRaises(ValueError):
            sleep.review(load("sleep/o80-16.json"), load("energy/blank.json"))
        with self.assertRaises(ValueError):
            sleep.review(load("sleep/blank.json"), load("energy/o80-16.json"))

    def test_16_sleep_same_capture(self):
        events, data = large(load("sleep/synthetic.json")), large(load("sleep/energy-synthetic.json"))
        result = sleep.review(events, data)
        self.assertEqual(result["target"]["ram_sku_gb"], 16)
        self.assertIsNone(result["verified_deep_residency_ms"])


class PairedEnergy(unittest.TestCase):
    def setUp(self):
        self.a = large(load("energy/synthetic.json"))
        self.a["runs"] = self.a["runs"][:1]
        self.b = copy.deepcopy(self.a)
        rename(self.b["runs"][0], "sim-105")

    def test_one_pair_never_proves_savings(self):
        for x in self.b["runs"][0]["intervals"]:
            x["battery_mW"] //= 2
        result = pair.compare(self.a, self.b)
        self.assertFalse(result["device_verified"])
        self.assertIsNone(result["verified_savings_percent"])
        self.assertIsNone(result["verified_runtime_h"])
        self.assertEqual(result["groups"][0]["relative_reduction_percent"], 50)
        self.assertEqual(result["groups"][0]["reduced_pairs"], 1)

    def test_regression_keeps_sign(self):
        for row in self.b["runs"][0]["intervals"]:
            row["battery_mW"] *= 2
        group = pair.compare(self.a, self.b)["groups"][0]
        self.assertEqual(group["relative_reduction_percent"], -100)
        self.assertEqual(group["increased_pairs"], 1)

    def test_unequal_sample_lengths_same_duration(self):
        r = self.b["runs"][0]["intervals"]
        r[:1] = [dict(r[0], end_ms=4000), dict(r[0], start_ms=4000)]
        self.assertEqual(pair.compare(self.a, self.b)["groups"][0]["discharge_difference_uj"], 0)

    def test_mixed_sku_rejected(self):
        self.b["target"] = dict(acceptance.TARGET)
        with self.assertRaisesRegex(ValueError, "target_or_kind"):
            pair.compare(self.a, self.b)

    def test_different_condition(self):
        for key, val in (("ambient_mC", 24000), ("wifi", False), ("network_mode", "tun"),
                         ("brightness_nits", 300), ("refresh_millihz", 120000),
                         ("present_millifps", 60000), ("keyboard_cover", False)):
            b = copy.deepcopy(self.b)
            b["runs"][0]["conditions"][key] = val
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "comparison.load"):
                pair.compare(self.a, b)

    def test_overlap_or_reuse_invalid(self):
        with self.assertRaisesRegex(ValueError, "reused_capture"):
            pair.compare(self.a, self.a)
        self.a["runs"] = []
        with self.assertRaises(ValueError):
            pair.compare(self.a, self.b)

    def test_plugged_in_excluded(self):
        a = large(load("energy/synthetic.json"))
        a["runs"] = a["runs"][1:2]
        b = copy.deepcopy(a)
        rename(b["runs"][0], "sim-106")
        with self.assertRaisesRegex(ValueError, "comparison.supply"):
            pair.compare(a, b)

    def test_incomplete_discharge(self):
        for s in self.a["runs"][0]["intervals"]:
            s.update(battery_mW=0, battery_direction="idle")
        with self.assertRaisesRegex(ValueError, "missing_discharge"):
            pair.compare(self.a, self.b)

    def test_shortened_run_is_not_a_saving(self):
        self.b["runs"][0]["intervals"].pop()
        with self.assertRaisesRegex(ValueError, "duration"):
            pair.compare(self.a, self.b)

    def test_initial_temp_is_disclosed(self):
        self.b["runs"][0]["intervals"][0]["battery_temp_mC"] = 32000
        report = pair.compare(self.a, self.b)["groups"][0]
        self.assertIn("battery_temp_mC", report["review_flags"])

    def test_observation_attributes(self):
        for i, d in enumerate((self.a, self.b)):
            # Exercise the observation schema on in-memory test data only.
            d["kind"] = "observation"
            rename(d["runs"][0], f"obs-{i+1:03d}")
            d["runs"][0].update(at_utc=f"2026-01-01T0{i}:00:00Z", log_sha256=("ab", "de")[i]*32,
                                firmware_sha256="cd"*32)
        result = pair.compare(self.a, self.b)
        self.assertFalse(result["device_verified"])
        for key, val in (("at_utc", "2026-01-01T00:01:00Z"), ("log_sha256", "ab"*32),
                         ("firmware_sha256", "ef"*32)):
            b = copy.deepcopy(self.b)
            b["runs"][0][key] = val
            with self.subTest(key=key), self.assertRaises(ValueError):
                pair.compare(self.a, b)


class Policy(unittest.TestCase):
    def demand(self):
        return demand.Demand(103, 1, 0, 1, 1023, 3, 334230000, 1795200000, 1795200000,
                             31, 10, 0, 50, 0, (demand.u32*4)(1000000, 0, 0, 0),
                             (demand.u32*4)(4000, 0, 0, 0))

    def test_opp_product_ceiling(self):
        t = demand.board_table()
        self.assertEqual([len(row) for row in t], [10, 10, 19, 12])
        self.assertTrue(all(hz <= 3_700_000_000 for row in t for hz, _, _ in row))
        self.assertEqual(t[-1][-1][0], 3696000000)

    def test_rank_lower_is_cheaper(self):
        d = self.demand()
        base, best, hz, elapsed = demand.rank(d, demand.board_table()[0])
        self.assertLess(best, base)
        self.assertTrue(d.floor <= hz < d.current)
        self.assertLessEqual(elapsed + d.margin, d.due[0])

    def test_tight_sibling_blocks_lowering(self):
        d = self.demand()
        d.cycles[1], d.due[1] = 1750000, 1030
        self.assertEqual(demand.rank(d, demand.board_table()[0])[2], 0)

    def test_expensive_switch_or_urgent(self):
        for key, val in (("urgent", 1), ("penalty", 2**32-1), ("delay", 2**32-1),
                         ("floor", 1795200000), ("eligible", 512)):
            d = self.demand()
            setattr(d, key, val)
            self.assertEqual(demand.rank(d, demand.board_table()[0])[2], 0)

    def test_interval_oracle(self):
        self.assertEqual(efficiency.optimum([]), 0)
        self.assertEqual(efficiency.optimum([(1, 3), (3, 4), (3, 3)]), 1)
        self.assertEqual(efficiency.optimum([(1, 2), (4, 5), (6, 8), (2, 7)]), 3)
        with self.assertRaises(ValueError):
            efficiency.optimum([(10, 4)])

    def test_no_claims_or_actuation(self):
        for key, val in (("measured_watts", 5), ("battery_life_hours", 9), ("hardware_writes", 1),
                         ("device_verified", True), ("panel_refresh_changed", True)):
            report = evidence.read("matrix")["native"]["efficiency"]
            report[key] = val
            with self.assertRaises(ValueError):
                qualification.power(report)

    def test_tampered_metrics(self):
        report = evidence.read("matrix")["native"]["efficiency"]
        qualification.power(report)
        for path in ("idle.cases", "demand.cases", "timers.aligned.hard_deadline_misses",
                     "timers.strict.after", "frames.reading.written_bytes", "frames.typing.full",
                     "frames.video24.skipped", "frames.no_history.stale_frames", "damage.differing_pixels"):
            change = copy.deepcopy(report)
            node = change
            *items, field = path.split(".")
            for key in items:
                node = node[key]
            node[field] += 1
            with self.subTest(path=path), self.assertRaises(ValueError):
                qualification.power(change)
