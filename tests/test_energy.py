"""Host-only energy arithmetic, time windows, input validation and evidence boundaries."""
import copy
import hashlib
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

from tools import energy_audit as energy


FIXTURES = energy.ROOT / "fixtures" / "energy"


def read(name):
    return json.loads((FIXTURES / (name + ".json")).read_bytes())


class IntegralTests(unittest.TestCase):
    def test_units_zero_and_exact_one_wh(self):
        for power, expected in ((0, 0), (1000, 1), (8000, 8)):
            result = energy.summarize([0, 3_600_000], [power])
            self.assertEqual(result["energy_uj"], 3_600_000_000 * expected)
            self.assertEqual(result["energy_wh"], expected)
            self.assertEqual(result["mean_w"], expected)
            self.assertIsNone(result["instantaneous_peak_w"])

    def test_short_uneven_intervals_are_time_weighted(self):
        summary = energy.summarize([0, 5, 1000], [201000, 1000])
        self.assertEqual(summary["mean_w"], 2)
        self.assertEqual(summary["energy_uj"], 2_000_000)
        self.assertEqual(summary["largest_interval_bounds_ms"], [0, 5])
        self.assertEqual(summary["largest_interval_mean_w"], 201)
        for stats in summary["windows_seconds"].values():
            self.assertEqual(stats, {"max_window": None, "unavailable": "too_short"})

    def test_optimum_can_end_on_a_boundary_and_start_inside_bin(self):
        peak = energy.rolling_max([0, 6, 10, 16], [1, 9, 0], [0, 6, 42, 42], 7)
        self.assertEqual((peak["start_ms"], peak["end_ms"], peak["energy_uj"]), (3, 10, 39))
        self.assertIsNone(energy.rolling_max([0, 6], [1], [0, 6], 7))
        for width in (True, 0, -2, 1.5):
            with self.assertRaises(ValueError):
                energy.rolling_max([0, 6], [1], [0, 6], width)

    def test_equal_peaks_use_earliest_window(self):
        result = energy.summarize([0, 15000, 30000, 45000, 60000, 75000], [4000] * 5)
        self.assertEqual(result["largest_interval_bounds_ms"], [0, 15000])
        self.assertEqual(result["windows_seconds"]["60"]["max_window"],
                         {"start_ms": 0, "end_ms": 60000, "energy_uj": 240_000_000, "mean_w": 4})

    def test_too_coarse_and_too_short_are_separate(self):
        res = energy.summarize([0, 15001, 30000, 45000, 60000], [4000] * 4)
        self.assertEqual(res["windows_seconds"]["60"]["unavailable"], "coarse_bins")
        self.assertIsNone(res["windows_seconds"]["60"]["max_window"])
        self.assertEqual(res["windows_seconds"]["300"]["unavailable"], "too_short")

    def test_seeded_window_against_one_ms_oracle(self):
        rng = random.Random(267)
        for _ in range(350):
            edges, powers, totals, oracle = [0], [], [0], []
            for _ in range(rng.randint(1, 15)):
                n, p = rng.randint(1, 11), rng.randint(0, 10)
                edges.append(edges[-1] + n)
                powers.append(p)
                totals.append(totals[-1] + p * n)
                oracle.extend([p] * n)
            width = rng.randint(1, edges[-1])
            exhaustive = [sum(oracle[i:i+width]) for i in range(len(oracle) - width + 1)]
            expected = max(exhaustive)
            actual = energy.rolling_max(edges, powers, totals, width)
            self.assertEqual((actual["start_ms"], actual["energy_uj"]),
                             (exhaustive.index(expected), expected))

    def test_invalid_nonnegative_series(self):
        for edges, powers in (([0], []), ([0, 0], [1]), ([1, 2], [1]), ([0, 100], [True]),
                              ([0, 1], [3.0]), ([0, 3, 2], [1, 2]), ([0, 3], [-1]),
                              ([0, 2], [2, 2]), ([0, energy.MAX_DURATION_MS + 1], [1])):
            with self.subTest(edges=edges, powers=powers), self.assertRaises(ValueError):
                energy.summarize(edges, powers)

    def test_budget_no_capacity_assumption(self):
        data = energy.budget()
        self.assertEqual(data["kind"], "arithmetic_only")
        self.assertEqual(data["usable_energy_wh"], 1)
        for watts, minutes in data["minutes_at_constant_w"].items():
            self.assertAlmostEqual(minutes * int(watts), 60)
        for hours, watts in data["mean_w_for_target_h"].items():
            self.assertAlmostEqual(int(hours) * watts, 1)


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.doc = read("synthetic")
        self.word, self.plugged, self.off, self.sleep = self.doc["runs"]

    def reject(self, obj, changes, why):
        old = dict(obj)
        try:
            obj.update(changes)
            with self.assertRaisesRegex(ValueError, "energy\\." + why + "$"):
                energy.review(self.doc)
        finally:
            obj.clear()
            obj.update(old)

    def assert_pending(self, report):
        self.assertTrue(report["record_valid"])
        self.assertEqual(report["status"], "blocked")
        self.assertFalse(report["device_verified"])
        self.assertIsNone(report["verified_power_wall_w"])
        self.assertIsNone(report["verified_runtime_h"])
        self.assertEqual(report["verified_daily_w"], dict.fromkeys(energy.WORKLOADS))
        for run in report["trace_summaries"]:
            self.assertIsNone(run["verified_power_wall_w"])

    def test_blank_no_device_results(self):
        blank = read("blank")
        self.assertEqual(blank, {**energy.CONTRACT, "kind": "template", "runs": []})
        report = energy.review(blank)
        self.assert_pending(report)
        self.assertEqual(report["trace_summaries"], [])
        md = energy.render(report)
        self.assertIn("暂无实机数据", md)
        for title in energy.WORKLOADS.values():
            self.assertIn("| " + title + " | 未知 | 未知 | 未知 |", md)

    def test_synthetic_word_mixed_intervals(self):
        snap = copy.deepcopy(self.doc)
        report = energy.review(self.doc)
        self.assert_pending(report)
        self.assertIn("合成回归数据", energy.render(report))
        self.assertEqual(self.doc, snap)
        run = report["trace_summaries"][0]
        watts = run["channels"]["battery_discharge"]
        self.assertAlmostEqual(watts["energy_wh"], 2220 / 3600)
        self.assertEqual(watts["energy_uj"], 2_220_000_000)
        self.assertEqual(run["battery_only_mean_w"], 3.7)
        self.assertEqual(watts["largest_interval_mean_w"], 17)
        self.assertEqual(watts["largest_interval_bounds_ms"], [290000, 300000])
        self.assertEqual([watts["windows_seconds"][w]["max_window"]["mean_w"]
                          for w in ("60", "300", "600")], [5.5, 3.9, 3.7])
        self.assertIsNone(run["channels"]["usb_input"])
        self.assertEqual(run["soc_scope"], "partial")
        self.assertEqual(run["conditions"]["present_millifps"], 24_000)
        self.assertEqual(run["conditions"]["refresh_millihz"], 60_000)

    def test_charging_and_discharge_do_not_cancel_and_limits_are_metadata(self):
        row = energy.review(self.doc)["trace_summaries"][1]
        self.assertIsNone(row["battery_only_mean_w"])
        self.assertEqual({k: v["mean_w"] for k, v in row["channels"].items()},
                         {"battery_discharge": 0.5, "battery_charge": 1, "usb_input": 11, "soc_rail": 7.5})
        self.assertEqual(row["reported_soc_limits_mW"], [7000, 10000])
        self.assertEqual(row["limit_reason_ms"], {"none": 30000, "thermal": 15000, "package_power": 15000})
        self.assertEqual(row["temperature_ranges_mC"]["soc"]["samples"], 4)
        self.assertIsNone(row["verified_power_wall_w"])
        self.assertIsNone(row["negotiated_limit_mW"])

    def test_adapter_contract_cannot_supply_missing_usb_reading(self):
        self.plugged.update(adapter="huawei_100_c", protocol="pps", negotiated_limit_mW=65000)
        before = energy.review(self.doc)["trace_summaries"][1]
        self.assertEqual(before["channels"]["usb_input"]["mean_w"], 11)
        self.plugged["channels"].remove("usb_input")
        for sample in self.plugged["intervals"]:
            del sample["usb_input_mW"]
        after = energy.review(self.doc)["trace_summaries"][1]
        self.assertIsNone(after["channels"]["usb_input"])
        self.assertEqual(after["channels"]["battery_charge"], before["channels"]["battery_charge"])
        self.assertEqual(after["negotiated_limit_mW"], 65000)
        self.assertIsNone(after["verified_power_wall_w"])

    def test_one_channel_never_synthesizes_other_meters(self):
        self.plugged["channels"] = ["soc_rail"]
        for sample in self.plugged["intervals"]:
            for key in ("usb_input_mW", "battery_mW", "battery_direction"):
                del sample[key]
        run = energy.review(self.doc)["trace_summaries"][1]
        self.assertIsNone(run["battery_only_mean_w"])
        for k in ("battery_discharge", "battery_charge", "usb_input"):
            self.assertIsNone(run["channels"][k])

    def test_screen_off_and_deep_sleep_need_distinct_residency(self):
        idle, asleep = energy.review(self.doc)["trace_summaries"][-2:]
        self.assertEqual([idle["sleep_residency_ms"], asleep["sleep_residency_ms"]], [0, 600000])
        self.reject(self.off, {"sleep_residency_ms": 1}, "sleep_mismatch")
        self.reject(self.sleep, {"sleep_residency_ms": 599999}, "sleep_mismatch")
        self.reject(self.sleep["conditions"], {"refresh_millihz": 120000}, "off_display")
        self.reject(self.off["conditions"], {"brightness_nits": 1}, "off_display")

    def test_all_screen_on_workloads_and_network_modes(self):
        for workload in ("desktop_idle", "word", "pdf", "chatgpt", "codex_cli", "codex_desktop",
                         "video", "steady_load"):
            for mode in ("none", "system_proxy", "tun"):
                with self.subTest(workload=workload, mode=mode):
                    self.word["workload"] = workload
                    self.word["conditions"]["network_mode"] = mode
                    record = energy.review(self.doc)
                    self.assert_pending(record)
                    run = record["trace_summaries"][0]
                    self.assertEqual(run["workload"], workload)
                    self.assertEqual(run["conditions"]["network_mode"], mode)

    def test_mixed_capture_timeline_and_units_blocked(self):
        for key, val in (("schema_version", True), ("power_unit", "instant_W"),
                         ("battery_positive", "discharge"), ("clock", "wall_ms"),
                         ("protection_policy", "custom")):
            self.reject(self.doc, {key: val}, "contract")
        for key, val in (("board", "violin"), ("storage_sku_gb", 256), ("ram_sku_gb", 12.0),
                         ("ram_sku_gb", 16), ("ProductBuildVersion", "26C5035r")):
            self.reject(self.doc["target"], {key: val}, "contract")
        self.reject(self.doc, {"runs": [self.word, self.word]}, "duplicate_capture")
        self.reject(self.word["intervals"][0], {"capture_id": "sim-002"}, "mixed_capture")
        self.reject(self.word["intervals"][0], {"start_ms": 1}, "time")
        for dt in (-1, 1):
            self.reject(self.word["intervals"][1], {"start_ms": 15000 + dt}, "time")
        for bad in (True, 0, -1, 2.0, energy.MAX_DURATION_MS + 1):
            self.reject(self.word["intervals"][0], {"end_ms": bad}, "time")

    def test_reject_missing_and_unexpected_fields(self):
        self.reject(self.doc, {"private_note": "bad"}, "document")
        self.reject(self.word, {"uri": "bad"}, "run")
        self.reject(self.word, {"workload": "generic"}, "workload")
        self.reject(self.word, {"channels": ["battery", "battery"]}, "channels")
        self.reject(self.word, {"channels": ["unknown"]}, "channels")
        self.reject(self.word, {"intervals": []}, "intervals")
        self.reject(self.word["intervals"][0], {"battery_W": -4}, "sample_fields")
        row = self.word["intervals"][0]
        del row["soc_rail_mW"]
        with self.assertRaisesRegex(ValueError, "sample_fields"):
            energy.review(self.doc)

    def test_polarity_rail_and_input_constraints(self):
        row = self.word["intervals"][0]
        for value in (1, 0, -1.5, True, "1"):
            why = "battery_direction" if type(value) is int else "battery_power"
            self.reject(row, {"battery_mW": value}, why)
        self.reject(row, {"battery_mW": 1, "battery_direction": "charge"}, "battery_direction")
        self.reject(self.word, {"channels": ["usb_input"]}, "usb_disconnected")
        self.reject(self.word, {"negotiated_limit_mW": 65000}, "unplugged_contract")
        self.reject(self.plugged, {"negotiated_limit_mW": 65000}, "negotiated_limit")
        self.reject(self.plugged, {"protocol": "pps", "negotiated_limit_mW": 0}, "negotiated_limit")
        self.reject(self.plugged, {"protocol": "none"}, "protocol")
        self.reject(self.plugged, {"adapter": "other"}, "adapter")
        self.reject(self.plugged["intervals"][0], {"usb_input_mW": 0}, "charge_source")
        for key in ("soc_rail_mW", "usb_input_mW"):
            for bad in (-1, True, 2.5, None):
                self.reject(self.plugged["intervals"][0], {key: bad}, "rail_power")

    def test_display_and_metadata_type_constraints(self):
        c = self.word["conditions"]
        for k, v in (("brightness_nits", 0), ("refresh_millihz", 0),
                     ("present_millifps", -1), ("picture_level_permille", 1001)):
            self.reject(c, {k: v}, "active_display")
        self.reject(c, {"wifi": 1}, "conditions")
        self.reject(c, {"ambient_mC": -273151}, "temperature")
        self.reject(c, {"network_mode": "guess"}, "network")
        self.reject(self.off, {"soc_scope": "package"}, "soc_scope")
        self.reject(self.word, {"soc_scope": None}, "soc_scope")
        sample = self.off["intervals"][0]
        self.reject(sample, {"charge_permille": 1001}, "state_of_charge")
        self.reject(sample, {"battery_temp_mC": False}, "temperature")
        self.reject(sample, {"limit_reason": "package_power"}, "limit_evidence")
        self.reject(sample, {"reported_soc_limit_mW": 3000}, "limit_value")
        self.reject(self.plugged["intervals"][1], {"reported_soc_limit_mW": None}, "limit_evidence")

    def test_file_kind_cannot_promote_a_synthetic_capture(self):
        self.reject(self.doc, {"kind": "template"}, "runs")
        self.reject(self.doc, {"kind": "observation"}, "capture_id")
        self.reject(self.doc, {"runs": []}, "runs")
        self.reject(self.word, {"log_sha256": "ab" * 32}, "synthetic_metadata")
        self.doc.update(kind="observation", runs=[self.word])
        self.word["capture_id"] = "obs-001"
        for sample in self.word["intervals"]:
            sample["capture_id"] = "obs-001"
        self.reject(self.word, {"log_sha256": "0" * 64}, "provenance")
        self.word.update(log_sha256="ab"*32, firmware_sha256="cd"*32, at_utc="2026-01-01T00:00:00Z")
        self.reject(self.word, {"at_utc": "2026-02-30T00:00:00Z"}, "utc")
        self.reject(self.word, {"firmware_sha256": "ab"*32}, "provenance")
        result = energy.review(self.doc)
        self.assert_pending(result)
        self.assertEqual(result["blocked"], ["manual_evidence_review"])
        self.assertIn("待复核", energy.render(result))

    def test_cli_reproducible_then_invalid_replaces_stale_output(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            inp = out / "source.json"
            obj, md = out / "summary.json", out / "summary.md"
            inp.write_bytes((FIXTURES / "synthetic.json").read_bytes())
            cmd = [sys.executable, "-B", str(energy.ROOT / "tools/energy_audit.py"),
                   "--input", str(inp), "--out", str(out)]
            public = subprocess.run(cmd, capture_output=True, check=True)
            self.assertIn(b"device_verified False", public.stdout)
            a, b = obj.read_bytes(), md.read_bytes()
            self.assertEqual(json.loads(a)["input_sha256"], hashlib.sha256(inp.read_bytes()).hexdigest())
            energy.run_file(inp, out)
            self.assertEqual((obj.read_bytes(), md.read_bytes()), (a, b))
            inp.write_bytes(b'{"secret":"sensitive","secret":2}')
            broken = subprocess.run(cmd, capture_output=True)
            self.assertEqual(broken.returncode, 2)
            bad = json.loads(obj.read_bytes())
            self.assertFalse(bad["record_valid"])
            self.assertFalse(bad["device_verified"])
            self.assertEqual(bad["blocked"], ["json.duplicate"])
            self.assertNotIn("trace_summaries", bad)
            self.assertNotIn(b"sim-001", md.read_bytes())
            self.assertNotIn(b"sensitive", obj.read_bytes() + md.read_bytes() + broken.stdout + broken.stderr)
            for content in (b'{"v":NaN}', b"[]", b"{", b"\xff", b" " * (2 * 1024 * 1024 + 1)):
                inp.write_bytes(content)
                self.assertFalse(energy.run_file(inp, out)["record_valid"])


if __name__ == "__main__":
    unittest.main()
