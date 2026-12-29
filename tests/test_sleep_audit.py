"""Read-only O80 sleep audit using synthetic files only."""
from copy import deepcopy
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

from tools import sleep_audit as s

FIX = s.ROOT / "fixtures" / "sleep"


def read(name):
    return json.loads((FIX / (name + ".json")).read_bytes())


def event(row, name):
    return next(e for e in row["events"] if e["event"] == name)


def omit(row, *names):
    row["events"] = [e for e in row["events"] if e["event"] not in names]


class SleepTests(unittest.TestCase):
    def setUp(self):
        self.doc, self.power = read("synthetic"), read("energy-synthetic")
        self.dark, self.shallow, self.deep = self.doc["runs"][:3]
        self.trace = self.power["runs"][2]

    def review(self):
        return s.review(self.doc, self.power)

    def bind(self, n=2):
        self.doc["runs"][n]["energy_run_sha256"] = s.energy_run_digest(self.power["runs"][n])

    def expect_bad(self, obj, updates, reason):
        earlier = dict(obj)
        try:
            obj.update(updates)
            with self.assertRaisesRegex(ValueError, reason + "$"):
                self.review()
        finally:
            obj.clear()
            obj.update(earlier)

    def assert_unverified(self, result):
        self.assertEqual(result["status"], "blocked")
        self.assertFalse(result["device_verified"])
        self.assertIsNone(result["verified_deep_residency_ms"])
        self.assertIsNone(result["verified_wake_delay_ms"])
        self.assertEqual(result["verified_recovery"], dict.fromkeys(s.PROBES))

    def test_blank_has_no_device_evidence(self):
        paired = json.loads((FIX.parent / "energy/blank.json").read_bytes())
        report = s.review(read("blank"), paired)
        self.assert_unverified(report)
        self.assertEqual(report["trace_summaries"], [])
        self.assertEqual(report["full_deep_cycle_records"], 0)
        self.assertIn("repeated_full_cycles_missing", report["blocked"])
        for label in s.PROBES.values():
            self.assertIn(f"| {label} | 未知 |", s.render(report))

    def test_equal_power_can_mean_three_distinct_states(self):
        before = deepcopy((self.doc, self.power))
        result = self.review()
        self.assertEqual(before, (self.doc, self.power))
        self.assert_unverified(result)
        self.assertIn("合成回归", s.render(result))
        self.assertEqual(result["state_counts"], {"screen_off": 1, "shallow": 1, "deep_sleep": 5})
        self.assertEqual(result["full_deep_cycle_records"], 2)
        self.assertIn("incomplete_recovery_evidence", result["blocked"])
        rows = result["trace_summaries"]
        self.assertEqual({r["battery_only_mean_w"] for r in rows}, {0.4})
        self.assertEqual([r["deep_ms"] for r in rows[:3]], [0, 0, 90000])
        self.assertEqual([r["shallow_ms"] for r in rows[:3]], [0, 40000, 0])
        self.assertEqual([r["state"] for r in rows[:3]], ["screen_off", "shallow", "deep_sleep"])
        self.assertEqual(rows[2]["initial_final_charge_permille"], [800, 799])
        self.assertEqual(rows[2]["resume_ack_delay_ms"], 2)
        self.assertEqual(rows[2]["probe_offset_from_wake_ms"]["visible_frame"], 6)
        self.assertIsNone(rows[0]["resume_ack_delay_ms"])
        self.assertFalse(rows[0]["full_deep_cycle_record"])
        self.assertFalse(rows[1]["full_deep_cycle_record"])

    def test_wake_signal_and_missing_mouse_and_frozen_clock(self):
        mouse, no_return, frozen = self.review()["trace_summaries"][-3:]
        self.assertEqual(mouse["recovery"]["bt_key"], "observed")
        self.assertEqual(mouse["recovery"]["bluetooth_link"], "observed")
        self.assertEqual(mouse["recovery"]["bt_motion"], "missing")
        self.assertIsNone(no_return["resume_ack_delay_ms"])
        self.assertEqual(no_return["deep_ms"], 30000)
        self.assertEqual(set(no_return["recovery"].values()), {"missing"})
        self.assertEqual(frozen["recovery"]["clock_after"], "failed")
        self.assertEqual(frozen["clock_error_ms"], -70000)
        for row in (mouse, no_return, frozen):
            self.assertFalse(row["full_deep_cycle_record"])

    def test_screen_off_cannot_be_promoted_by_editing_energy_label(self):
        self.power["runs"][0].update(workload="deep_sleep", sleep_residency_ms=20000)
        self.bind(0)
        with self.assertRaisesRegex(ValueError, "energy_state"):
            self.review()

    def test_deep_cannot_use_screen_off_energy(self):
        self.trace.update(workload="screen_off", sleep_residency_ms=0)
        self.bind()
        with self.assertRaisesRegex(ValueError, "energy_state"):
            self.review()

    def test_relabelling_shallow_requires_independent_counters(self):
        self.expect_bad(event(self.shallow, "shallow_enter"), {"event": "deep_enter"}, "residency")
        self.expect_bad(event(self.dark, "dark_active"), {"event": "deep_enter"}, "entry")
        self.expect_bad(event(self.deep, "deep_enter"), {"event": "dark_active"}, "entry")
        self.expect_bad(event(self.deep, "deep_enter"), {"event": "shallow_enter"}, "residency")

    def test_counter_residency_must_cover_exact_interval(self):
        end = event(self.deep, "wake_signal")["value"]
        for bad in (0, 399, 400, 90399, 90401):
            self.expect_bad(end, {"deep_ms": bad}, "residency")
        self.expect_bad(end, {"deep_ms": 90399, "shallow_ms": 201}, "residency")
        self.expect_bad(end, {"shallow_ms": 201}, "residency")
        self.expect_bad(event(self.dark, "wake_signal")["value"], {"deep_ms": 401}, "residency")
        for bad in (True, -1, 1.0, "90400", None, 2**63):
            self.expect_bad(end, {"deep_ms": bad}, "counter")

    def test_pair_digest_and_cross_file_identity(self):
        self.expect_bad(self.deep, {"energy_run_sha256": "f"*64}, "energy_digest")
        self.expect_bad(self.deep, {"at_utc": "2026-01-01T00:00:00Z"}, "source_mismatch")
        self.expect_bad(self.deep, {"firmware_sha256": "ab"*32}, "source_mismatch")
        self.expect_bad(self.deep, {"log_sha256": "cd"*32}, "source_mismatch")
        self.expect_bad(self.deep, {"capture_id": "sim-999"}, "missing_energy_run")
        self.expect_bad(self.trace["intervals"][0], {"battery_mW": -401}, "energy_digest")
        self.expect_bad(self.trace["intervals"][0], {"capture_id": "sim-101"}, "energy.mixed_capture")
        self.expect_bad(event(self.deep, "wake_signal"), {"capture_id": "sim-101"}, "sleep.mixed_capture")

    def test_cross_check_duration_charge_and_battery(self):
        self.expect_bad(event(self.deep, "wake_signal"), {"t_ms": 90004}, "energy_duration")
        self.expect_bad(event(self.deep, "wake_signal")["value"], {"charge_permille": 800}, "charge_mismatch")
        self.expect_bad(event(self.deep, "deep_enter")["value"], {"charge_permille": 799}, "charge_mismatch")
        self.trace.update(channels=["soc_rail"], soc_scope="unknown")
        for sample in self.trace["intervals"]:
            sample.pop("battery_direction")
            sample.pop("battery_mW")
            sample.update(soc_rail_mW=123)
        self.bind()
        with self.assertRaisesRegex(ValueError, "missing_battery"):
            self.review()

    def test_energy_schema_is_validated_before_join(self):
        self.expect_bad(self.power, {"power_unit": "instant_W"}, "energy.contract")
        self.expect_bad(self.trace["conditions"], {"refresh_millihz": 60000}, "energy.off_display")
        self.expect_bad(self.trace, {"sleep_residency_ms": 0}, "energy.sleep_mismatch")
        self.expect_bad(self.trace["intervals"][0], {"battery_direction": "charge"}, "energy.battery_direction")
        self.expect_bad(self.trace["intervals"][1], {"start_ms": 45100}, "energy.time")
        self.trace["conditions"]["wifi"] = False
        self.bind()
        with self.assertRaisesRegex(ValueError, "energy_peripheral"):
            self.review()

    def test_bijective_matching_with_reordered_rows(self):
        original = self.review()
        self.power["runs"].reverse()
        self.doc["runs"].reverse()
        self.assertEqual(self.review(), original)
        self.expect_bad(self.doc, {"runs": self.doc["runs"][:-1]}, "unmatched_energy")
        self.expect_bad(self.doc, {"runs": self.doc["runs"] + [self.deep]}, "duplicate_capture")
        self.expect_bad(self.power, {"runs": self.power["runs"][:-1]}, "missing_energy_run")

    def test_device_build_source_and_redaction_rules(self):
        for key, val in (("board", "violin"), ("ram_sku_gb", 12.0), ("storage_sku_gb", 256),
                         ("ProductBuildVersion", "26C5035r"), ("ProductBuildVersion", "26C91")):
            self.expect_bad(self.doc["target"], {key: val}, "sleep.contract")
        self.expect_bad(self.doc, {"protection_policy": "override"}, "sleep.contract")
        self.expect_bad(self.doc, {"schema_version": True}, "sleep.contract")
        self.expect_bad(self.doc, {"clock": "uptime"}, "sleep.contract")
        self.expect_bad(self.doc, {"kind": "observation"}, "energy_kind")
        self.expect_bad(self.doc, {"private_note": "text"}, "document")
        self.expect_bad(self.deep, {"serial": "text"}, "run_fields")
        self.expect_bad(event(self.deep, "bt_key"), {"key": "x"}, "event_fields")
        self.expect_bad(event(self.deep, "wifi_link"), {"ssid": "network"}, "event_fields")

    def test_event_sequence_and_time(self):
        self.expect_bad(event(self.deep, "panel_off"), {"t_ms": 4}, "event_time")
        self.expect_bad(event(self.deep, "panel_off"), {"t_ms": False}, "event_time")
        self.expect_bad(event(self.deep, "baseline"), {"t_ms": 1}, "event_time")
        self.expect_bad(event(self.deep, "suspend_request"), {"value": True}, "request")
        self.expect_bad(event(self.deep, "wake_signal"), {"event": "edge"}, "missing_wake")
        self.expect_bad(event(self.deep, "wake_signal")["value"], {"source": "private"}, "wake_source")
        self.expect_bad(event(self.deep, "clock_after"), {"event": "panel_on"}, "duplicate_event")
        self.expect_bad(event(self.deep, "clock_after"), {"event": "status"}, "unexpected_event")
        self.expect_bad(event(self.deep, "clock_after"), {"value": True}, "clock_type")
        self.expect_bad(event(self.deep, "visible_frame"), {"value": 1}, "probe_value")
        omit(self.deep, "resume_ack")
        with self.assertRaisesRegex(ValueError, "resume_order"):
            self.review()

    def test_baseline_prevents_new_peripheral_counting_as_recovery(self):
        base = event(self.deep, "baseline")["value"]
        self.expect_bad(base, {"panel_on": False}, "baseline_display")
        self.expect_bad(base, {"wifi_link": False}, "baseline_dependency")
        self.expect_bad(base, {"cover_key": 0}, "baseline")
        self.expect_bad(base, {"bt_motion": False}, "new_peripheral")
        base["bt_motion"] = False
        omit(self.deep, "bt_motion")
        row = self.review()["trace_summaries"][2]
        self.assertEqual(row["recovery"]["bt_motion"], "no_baseline")
        self.assertFalse(row["full_deep_cycle_record"])

    def test_no_panel_only_no_link_only_success(self):
        omit(self.deep, "visible_frame", "wifi_transfer", "bt_motion", "bt_key", "cover_key")
        row = self.review()["trace_summaries"][2]
        for key in ("panel_on", "wifi_link", "bluetooth_link"):
            self.assertEqual(row["recovery"][key], "observed")
        for key in ("visible_frame", "wifi_transfer", "bt_motion", "bt_key", "cover_key"):
            self.assertEqual(row["recovery"][key], "missing")
        self.assertFalse(row["full_deep_cycle_record"])

    def test_function_probes_require_matching_parent(self):
        for parent in ("panel_on", "wifi_link", "bluetooth_link"):
            self.expect_bad(event(self.deep, parent), {"value": False}, "dependency")
        omit(self.deep, "panel_on")
        with self.assertRaisesRegex(ValueError, "dependency"):
            self.review()

    def test_missing_source_and_negative_probe_preserved(self):
        event(self.deep, "wake_signal")["value"]["source"] = "unknown"
        result = self.review()
        self.assertTrue(result["trace_summaries"][2]["all_probes_observed"])
        self.assertFalse(result["trace_summaries"][2]["full_deep_cycle_record"])
        self.assertIn("repeated_full_cycles_missing", result["blocked"])
        event(self.deep, "cover_key")["value"] = False
        self.assertEqual(self.review()["trace_summaries"][2]["recovery"]["cover_key"], "failed")

    def test_forward_and_backward_clock_discontinuity(self):
        after = event(self.deep, "clock_after")
        expected = after["value"]
        for offset in (1, -1, 600000, -100000):
            after["value"] = expected + offset
            row = self.review()["trace_summaries"][2]
            self.assertEqual(row["clock_error_ms"], offset)
            self.assertEqual(row["recovery"]["clock_after"], "failed")
            self.assertFalse(row["full_deep_cycle_record"])

    def test_independent_probe_orders_with_exact_dependencies(self):
        events = self.deep["events"]
        prefix = events[:6]
        probes = events[6:-1]
        clock = events[-1]
        rng = random.Random(730)
        totals = {True: 0, False: 0}
        for _ in range(200):
            rng.shuffle(probes)
            for idx, probe in enumerate(probes):
                probe["t_ms"] = prefix[-1]["t_ms"] + 1 + idx
            self.deep["events"] = [*prefix, *probes, clock]
            positions = {e["event"]: i for i, e in enumerate(probes)}
            valid = (positions["wifi_link"] < positions["wifi_transfer"] and
                     positions["panel_on"] < positions["visible_frame"] and
                     positions["bluetooth_link"] < min(positions["bt_key"], positions["bt_motion"]))
            totals[valid] += 1
            if valid:
                self.assertTrue(self.review()["trace_summaries"][2]["full_deep_cycle_record"])
            else:
                with self.assertRaisesRegex(ValueError, "dependency"):
                    self.review()
        self.assertTrue(all(totals.values()))

    def test_observation_still_needs_manual_review_and_multiple_sources(self):
        self.doc["kind"] = self.power["kind"] = "observation"
        for n, (run, power) in enumerate(zip(self.doc["runs"], self.power["runs"])):
            meta = dict(capture_id=f"obs-{n:03d}", at_utc=f"2026-01-01T0{n}:00:00Z",
                        log_sha256="ab"*32, firmware_sha256="cd"*32)
            run.update(meta)
            power.update(meta)
            for item in run["events"] + power["intervals"]:
                item["capture_id"] = meta["capture_id"]
            self.bind(n)
        result = self.review()
        self.assert_unverified(result)
        self.assertIn("manual_evidence_review", result["blocked"])
        self.assertIn("待人工复核", s.render(result))
        self.doc["runs"][1]["at_utc"] = self.power["runs"][1]["at_utc"] = self.doc["runs"][0]["at_utc"]
        self.bind(1)
        with self.assertRaisesRegex(ValueError, "duplicate_source"):
            self.review()

    def test_invalid_input_replaces_prior_report_and_returns_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            path = out / "events.json"
            paired = out / "power.json"
            path.write_bytes((FIX / "synthetic.json").read_bytes())
            paired.write_bytes((FIX / "energy-synthetic.json").read_bytes())
            cmd = [sys.executable, "-B", str(s.ROOT / "tools/sleep_audit.py"),
                   "--input", str(path), "--energy", str(paired), "--out", str(out)]
            ok = subprocess.run(cmd, check=True, capture_output=True)
            self.assertIn(b"device_verified False", ok.stdout)
            md, obj = out / "summary.md", out / "summary.json"
            original = md.read_bytes(), obj.read_bytes()
            self.assertIn(b"sim-101", original[0])
            s.run_file(path, paired, out)
            self.assertEqual(original, (md.read_bytes(), obj.read_bytes()))
            paired.write_bytes(b'{"note":"sensitive","note":1}')
            bad = subprocess.run(cmd, capture_output=True)
            self.assertEqual(bad.returncode, 2)
            record = json.loads(obj.read_bytes())
            self.assert_unverified(record)
            self.assertFalse(record["record_valid"])
            self.assertEqual(record["blocked"], ["json.duplicate"])
            self.assertNotIn("trace_summaries", record)
            self.assertNotIn(b"sim-101", md.read_bytes())
            self.assertNotIn(b"sensitive", md.read_bytes() + obj.read_bytes() + bad.stdout + bad.stderr)
            paired.write_bytes((FIX / "energy-synthetic.json").read_bytes())
            for invalid in (b"\xff", b'{"event":NaN}', b"[]", b" "*2097153):
                path.write_bytes(invalid)
                self.assertFalse(s.run_file(path, paired, out)["record_valid"])


if __name__ == "__main__":
    unittest.main()
