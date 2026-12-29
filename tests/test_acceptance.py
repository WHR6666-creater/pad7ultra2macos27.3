"""Host-only tests. No account, network, system settings or physical peripherals."""
import json
import tempfile
import unittest
from pathlib import Path

from tools import acceptance as a

ROOT = Path(__file__).resolve().parents[1]
META = {"at_utc": "2026-01-02T03:04:05Z", "firmware_sha256": "cd" * 32, "log_sha256": "ab" * 32}


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.template = a.template()
        self.data = a.template()
        self.data["kind"] = "synthetic"
        self.sample = self.data["power"][0]
        self.sample.update(**META, input_v=4.5, input_a=1.2, battery_w=-0.5, battery_temp_c=22.3, charge_pct=65)
        self.data["power"] = [self.sample]

    def test_template_distribution_and_nonpromotion(self):
        doc = json.loads((ROOT / "fixtures/acceptance/template.json").read_bytes())
        self.assertEqual(doc, self.template)
        result = a.validate(doc)
        self.assertTrue(result["record_valid"])
        self.assertFalse(result["device_verified"])
        self.assertEqual(result["status"], "blocked")
        self.assertTrue(all(row["level"] == "planned" and row["blocked"] for row in result["cases"]))
        self.assertEqual([row["port"] for row in result["power"]], ["unknown", "USB-A", "USB-C"])
        self.assertTrue(all(row["input_w"] == row["battery_w"] == "unknown" for row in result["power"]))

    def test_distinct_deliverables(self):
        required = {
            "native_xnu", "memory_10gib", "memory_11gib", "word_zh_input", "word_save", "pdf_zoom",
            "chatgpt_login", "chatgpt_message", "codex_cli", "codex_desktop", "computer_use",
            "clash_system_proxy", "clash_tun", "gop", "g925_metal", "display_120hz", "windowserver",
            "wifi_mt6639", "bluetooth_mouse", "bluetooth_keyboard", "pogo_keyboard", "wake", "deep_sleep",
        }
        self.assertTrue(required.issubset(a.CASES))
        self.assertEqual(len(a.CASES), len(set(a.CASES.values())))

    def test_measured_power_not_nameplate(self):
        result = a.validate(self.data)["power"][0]
        self.assertEqual(result["input_w"], 5.4)
        self.assertEqual(result["battery_w"], -0.5)
        self.sample["input_a"] = "unknown"
        self.assertEqual(a.validate(self.data)["power"][0]["input_w"], "unknown")
        self.sample["input_a"] = 0.0
        self.assertEqual(a.validate(self.data)["power"][0]["input_w"], 0)

    def test_malformed_power_values(self):
        for key, value in (("input_v", -1), ("input_a", True), ("charge_pct", 101), ("battery_w", "120"),
                           ("battery_temp_c", float("nan")), ("input_a", float("inf")), ("protocol", "x|y"),
                           ("adapter_model", "C:\\private\\model"), ("at_utc", "2026-02-30T01:01:01Z"),
                           ("log_sha256", "0" * 64), ("firmware_sha256", "unknown")):
            with self.subTest(key=key, value=value):
                original = self.sample[key]
                self.sample[key] = value
                with self.assertRaises(ValueError):
                    a.validate(self.data)
                self.sample[key] = original

    def test_no_mix_of_fusion_ports(self):
        self.template["power"][1]["port"] = "USB-C"
        with self.assertRaisesRegex(ValueError, "power.port"):
            a.validate(self.template)

    def test_no_missing_or_duplicated_adapter(self):
        self.template["power"][1] = self.template["power"][2]
        with self.assertRaisesRegex(ValueError, "template.adapter_set"):
            a.validate(self.template)
        self.data["power"].append(self.sample.copy())
        with self.assertRaisesRegex(ValueError, "power.duplicate"):
            a.validate(self.data)

    def test_no_unapproved_settings_or_credentials(self):
        for field in ("password", "serial", "token", "device_verified", "force_charge", "account"):
            with self.subTest(field=field):
                doc = self.data | {field: True}
                with self.assertRaisesRegex(ValueError, "record.fields"):
                    a.validate(doc)
        self.data["protection_policy"] = "change"
        with self.assertRaisesRegex(ValueError, "record.protection_policy"):
            a.validate(self.data)

    def test_mismatched_board_and_build_block(self):
        for key, value in (("board", "O81A"), ("execution", "VM"), ("ProductBuildVersion", "26C5035r"),
                           ("ram_sku_gb", 16), ("storage_sku_gb", 1024)):
            old = self.data["target"][key]
            self.data["target"][key] = value
            with self.assertRaisesRegex(ValueError, "record.target"):
                a.validate(self.data)
            self.data["target"][key] = old

    def test_no_unreviewed_or_synthetic_device_pass(self):
        self.data["observations"] = [dict(case="word_save", observed="met", repetitions=2, **META)]
        for kind in ("synthetic", "observation"):
            self.data["kind"] = kind
            result = a.validate(self.data)
            case = next(r for r in result["cases"] if r["case"] == "word_save")
            self.assertTrue(case["blocked"])
            self.assertEqual(case["level"], "planned")
            self.assertFalse(result["device_verified"])
        self.data["observations"][0].update(observed="not_met", repetitions=1)
        case = next(r for r in a.validate(self.data)["cases"] if r["case"] == "word_save")
        self.assertIn("repeat_required", case["blocked"])
        self.assertIn("negative_or_inconclusive_record", case["blocked"])

    def test_duplicate_or_unrecognized_event(self):
        item = dict(case="word_save", observed="met", repetitions=2, **META)
        self.data["observations"] = [item, item.copy()]
        with self.assertRaisesRegex(ValueError, "observation.duplicate"):
            a.validate(self.data)
        self.data["observations"] = [item | {"case": "all"}]
        with self.assertRaisesRegex(ValueError, "observation.case"):
            a.validate(self.data)

    def test_no_stale_or_private_error_output(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "reports") as tmp:
            folder = Path(tmp)
            record = folder / "input.json"
            record.write_text(json.dumps(self.data), encoding="utf-8")
            self.assertTrue(a.run(record, folder)["record_valid"])
            record.write_text('{"secret":"sensitive"}', encoding="utf-8")
            self.assertFalse(a.run(record, folder)["record_valid"])
            report = json.loads((folder / "acceptance.json").read_bytes())
            self.assertFalse(report["record_valid"])
            self.assertNotIn("sensitive", str(report))
            self.assertNotIn("5.4", (folder / "acceptance.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
