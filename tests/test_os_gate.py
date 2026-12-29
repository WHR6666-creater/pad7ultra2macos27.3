"""Offline build identity and component evidence regression suite."""
import json
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import os_gate as gate
from tools.os_records import parse_json

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "fixtures/os"


class BuildGateTests(unittest.TestCase):
    def setUp(self):
        self.manifest = parse_json((FIX / "synthetic-manifest.json").read_bytes())
        self.system = plistlib.loads((FIX / "synthetic-SystemVersion.plist").read_bytes())
        self.observed = parse_json((FIX / "synthetic-abi.json").read_bytes())

    def verify(self):
        return gate.check(self.manifest, self.system, self.observed)

    def test_old_profile_name_final_override(self):
        result = self.verify()
        self.assertEqual(result["profile"], "macos-27.3-26C5035r")
        self.assertEqual(result["resolved"]["ProductBuildVersion"], "26C62")
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["kind"], "synthetic")
        self.assertFalse(result["device_verified"] or result["boot_authorized"])

    def test_macos_27_label_does_not_confirm_target(self):
        self.manifest["profile"] = "macos-27"
        self.manifest["resolved"]["ProductBuildVersion"] = "26C5035r"
        result = self.verify()
        self.assertEqual(result["resolved"]["classification"], "beta")
        self.assertIn("resolved.target_not_confirmed", result["blocked"])
        self.assertIn("artifact.manifest_mismatch", result["blocked"])

    def test_comparison_build_in_all_sources_still_blocked(self):
        for rec in (self.manifest["resolved"], self.system, self.observed):
            rec.update(ProductBuildVersion="26C91", ProductVersion="27.3.1")
        for manifest in (self.manifest, self.observed):
            for item in manifest["abi"].values():
                item["ProductBuildVersion"] = "26C91"
        result = self.verify()
        self.assertEqual(result["artifact"]["classification"], "comparison-only")
        self.assertEqual(result["status"], "blocked")
        self.assertNotIn("artifact.manifest_mismatch", result["blocked"])

    def test_artifact_different_build(self):
        self.system["ProductBuildVersion"] = "26C91"
        errors = self.verify()["blocked"]
        self.assertIn("artifact.inconsistent_version_build", errors)
        self.assertIn("artifact.manifest_mismatch", errors)

    def test_missing_product_fields(self):
        for record in (self.manifest["resolved"], self.observed, self.system):
            for key in gate.FIELDS:
                with self.subTest(key=key):
                    old = record.pop(key)
                    self.assertEqual(self.verify()["status"], "blocked")
                    record[key] = old

    def test_wrong_target(self):
        for field, value in (("arch", "x86_64"), ("device", "violin"), ("board", "O81A"),
                             ("kind", "candidate"), ("schema_version", True)):
            with self.subTest(field=field):
                old = self.manifest[field]
                self.manifest[field] = value
                self.assertEqual(self.verify()["status"], "blocked")
                self.manifest[field] = old

    def test_arm64e_target_and_cross_abi_mismatch(self):
        self.manifest["arch"] = "arm64e"
        for item in self.manifest["abi"].values():
            item["arch"] = "arm64e"
        self.assertIn("observation.arch_mismatch", self.verify()["blocked"])
        self.observed["arch"] = "arm64e"
        for item in self.observed["abi"].values():
            item["arch"] = "arm64e"
        self.assertEqual(self.verify()["status"], "matched")

    def test_wrong_product_and_duplicate_plist_rejected(self):
        self.system["ProductName"] = "iPadOS"
        self.assertIn("artifact.product_name_mismatch", self.verify()["blocked"])
        duplicate = b"<key>ProductVersion</key><string>27.3</string>"
        with self.assertRaises(ValueError):
            gate._system_version(b"<plist><dict>" + duplicate * 2 + b"</dict></plist>")

    def test_missing_kernel_or_component(self):
        for source in (self.observed, self.manifest):
            for key in list(source["abi"]):
                old = source["abi"].pop(key)
                self.assertEqual(self.verify()["status"], "blocked")
                source["abi"][key] = old

    def test_abi_evidence_mismatch(self):
        row = self.observed["abi"]["MockPlatform"]
        for key, bad in (("interface", "other"), ("sha256", "12" * 32), ("arch", "x86_64"),
                         ("ProductBuildVersion", "26C5035r"), ("page_size", 4096),
                         ("source", "test-manifest"), ("source", "unknown"), ("sha256", "0" * 64)):
            with self.subTest(field=key):
                old = row[key]
                row[key] = bad
                self.assertEqual(self.verify()["status"], "blocked")
                row[key] = old

    def test_matching_mixed_page_sizes_rejected(self):
        for source in (self.observed, self.manifest):
            source["abi"]["kernel"]["page_size"] = 4096
        self.assertIn("observation.abi.mixed_page_sizes", self.verify()["blocked"])

    def test_incomplete_component_contract(self):
        self.manifest["required_components"] = ["MockPlatform", "MockPlatform"]
        self.assertIn("manifest.required_components.missing_or_invalid", self.verify()["blocked"])

    def test_target_fixture_is_blocked(self):
        result = gate.check(parse_json((FIX / "target.json").read_bytes()))
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["kind"], "candidate")
        self.assertIn("system_version.missing", result["blocked"])
        self.assertIn("observation.missing", result["blocked"])

    def test_multiple_builds_separate_outputs_and_cache_keys(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "reports") as tmp:
            temp = Path(tmp)
            manifest = FIX / "synthetic-manifest.json"
            observed = FIX / "synthetic-abi.json"
            first = gate.run(manifest, FIX / "synthetic-SystemVersion.plist", observed, temp)
            self.system.update(ProductBuildVersion="26C91", ProductVersion="27.3.1")
            (temp / "comparison.plist").write_bytes(plistlib.dumps(self.system, fmt=plistlib.FMT_BINARY))
            second = gate.run(manifest, temp / "comparison.plist", observed, temp)
            self.assertNotEqual(first["cache_key"], second["cache_key"])
            self.assertNotEqual(gate.slot(first), gate.slot(second))
            for report in (first, second):
                actual = parse_json((temp / gate.slot(report) / "gate.json").read_bytes())
                self.assertEqual(actual, report)
            self.assertEqual(parse_json((temp / "latest.json").read_bytes())["status"], "blocked")
            self.assertEqual(second["artifact"]["ProductBuildVersion"], "26C91")

    def test_cli_malformed_input_never_reuses_success(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "reports") as tmp:
            temp = Path(tmp)
            data = temp / "malformed.plist"
            cli = [sys.executable, str(ROOT / "tools/os_gate.py"), "--out", tmp, "--input",
                   str(FIX / "synthetic-manifest.json"), "--abi", str(FIX / "synthetic-abi.json"),
                   "--system-version"]
            ok = subprocess.run(cli + [str(FIX / "synthetic-SystemVersion.plist")], capture_output=True)
            self.assertEqual(ok.returncode, 0, ok.stderr)
            data.write_bytes(b"<plist><dict>")
            broken = subprocess.run(cli + [str(data)], capture_output=True)
            self.assertEqual(broken.returncode, 2, broken.stderr)
            latest = json.loads((temp / "latest.json").read_text(encoding="utf-8"))
            self.assertEqual(latest["status"], "blocked")
            self.assertIn("artifact.unreadable", parse_json((temp / latest["report"]).read_bytes())["blocked"])

    def test_duplicate_json_and_path_labels_rejected(self):
        with self.assertRaises(ValueError):
            parse_json(b'{"kind":"candidate","kind":"synthetic"}')
        for label in ("../../", "\\\\host\\share", None, ["27"]):
            self.manifest["profile"] = label
            self.manifest["resolved"]["ProductVersion"] = label
            result = self.verify()
            self.assertEqual(result["status"], "blocked")
            self.assertIn("synthetic/unknown-26C62", gate.slot(result).as_posix())


if __name__ == "__main__":
    unittest.main()
