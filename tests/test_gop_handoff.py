import json
from pathlib import Path
import unittest

from tools.gop_handoff import check


class HandoffTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / "fixtures/input/gop-handoff.json"
        self.obj = json.loads(path.read_text(encoding="utf-8"))

    def test_consistency_only(self):
        result = check(self.obj)
        self.assertEqual(result["page_sizes_checked"], [4096, 16384])
        self.assertFalse(result["map_authorized"])
        self.assertIsNone(result["scanout_after_exit_boot_services"])
        self.assertIsNone(result["window_server"])

    def test_mixed_boot_and_format(self):
        for key in ("build", "capture_id", "firmware", "device"):
            with self.assertRaises(ValueError):
                check({**self.obj, "gop": {**self.obj["gop"], key: "stale"}})
        self.obj["gop"]["mode"]["format"] = 0
        with self.assertRaisesRegex(ValueError, "mu_format"):
            check(self.obj)

    def test_efi_conflict_and_tee(self):
        mem = self.obj["memory"]
        mem["windows"][0]["end"] = "0x21001000"
        with self.assertRaisesRegex(ValueError, "inconsistent_ownership"):
            check(self.obj)
        mem["windows"][0]["end"] = "0x20000000"
        mem["exclude"].append({"start": "0x21000001", "size": 1, "source": "dt:/tee", "reason": "TEE"})
        with self.assertRaisesRegex(ValueError, "inconsistent_ownership"):
            check(self.obj)

    def test_ambiguous_framebuffer(self):
        self.obj["memory"]["exclude"][1]["reason"] = "framebuffer+TEE"
        with self.assertRaisesRegex(ValueError, "inconsistent_ownership"):
            check(self.obj)

    def test_single_byte_gap(self):
        mem = self.obj["memory"]
        mem["exclude"] = [mem["exclude"][1]]
        mem["exclude"][0]["size"] -= 1
        with self.assertRaisesRegex(ValueError, "missing_display_reservation"):
            check(self.obj)

    def test_outside_bank(self):
        self.obj["memory"]["ram"][0]["end"] = "0x21000001"
        with self.assertRaisesRegex(ValueError, "outside_declared_bank0"):
            check(self.obj)


if __name__ == "__main__":
    unittest.main()
