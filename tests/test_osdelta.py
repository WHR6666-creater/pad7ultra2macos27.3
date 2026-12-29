"""Offline checks for the O80 OS metadata projection. No upstream trees are needed."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import osdelta as audit


class ProfileEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.data = audit.load_evidence()

    def reject(self, msg):
        with self.assertRaisesRegex(ValueError, msg):
            audit.compare(self.data)

    def test_official_alias_does_not_select_release(self):
        result = audit.compare(self.data)
        aliases = result["profile_selection"]
        for alias in ("macos-27", "macos-27.3"):
            self.assertEqual(aliases["upstream"][alias], audit.BETA)
            self.assertEqual(aliases["candidate"][alias], "ambiguous")
        self.assertEqual(aliases["upstream"][audit.FINAL], "absent")
        self.assertEqual(aliases["candidate"][audit.FINAL], audit.FINAL)
        self.assertEqual(result["main_changed_paths"], 212)

    def test_release_is_metadata_only(self):
        result = audit.compare(self.data)
        self.assertEqual(result["evidence"], "host-verified")
        self.assertEqual(result["native_26C62"], "blocked")
        self.assertEqual(result["profiles"]["candidate"]["build"], "26C62")
        self.assertEqual(result["profiles"]["candidate"]["abi_entries"], 0)
        self.assertEqual(result["abi_declarations"]["matching_claims"], 10)
        self.assertIs(result["abi_declarations"]["userland_abi_verified_for_o80"], False)
        self.assertIs(result["abi_declarations"]["kernelcache_binary_examined"], False)
        self.assertEqual(result["local_dry_run"]["candidate"]["arch.page_size"], 4096)
        self.assertEqual(result["public_jinghu"]["board"]["page_size"], 16384)
        self.assertIsNone(result["local_dry_run"]["candidate"]["payload.runtime.build"])
        self.assertIsNone(result["memory"]["xnu_adopted_bytes"])
        self.assertIsNone(result["memory"]["runtime_available_bytes"])

    def test_frozen_json_is_reproducible(self):
        self.assertEqual(audit.encode(audit.compare(self.data)), audit.encode(audit.compare(audit.load_evidence())))

    def test_pin_drift(self):
        self.data["pins"]["candidate"]["commit"] = "0" * 40
        self.reject("snapshot.pin")

    def test_catalog_drift(self):
        self.data["profile_names"]["upstream"].append(audit.FINAL)
        self.reject("profile.catalog_changed")

    def test_renamed_beta_with_old_build(self):
        self.data["profiles"]["candidate"]["build"] = "26C5035r"
        self.reject("profile.build")

    def test_release_does_not_accept_beta_digest(self):
        profiles = self.data["profiles"]
        profiles["candidate"]["digests"]["app_image_sha256"] = profiles["upstream"]["digests"]["app_image_sha256"]
        self.reject("profile.inherited_beta_digest")

    def test_other_point_release(self):
        self.data["local_dry_run"]["candidate"]["payload.runtime.build"] = "26C91"
        self.reject("layers.conflict")

    def test_wrong_asset_filename(self):
        self.data["profiles"]["candidate"]["locator_basename"] = "UniversalMac_27.3_26C5035r_Restore.ipsw"
        self.reject("profile.locator")

    def test_abi_declaration_bound_to_correct_blob(self):
        obj = next(iter(self.data["abi_declarations"]["prelink"].values()))
        obj["git_blob"] = "a" * 40
        self.reject("abi.origin")

    def test_wrong_kernelcache_declaration(self):
        obj = next(iter(self.data["abi_declarations"]["sheng"].values()))
        obj["declared_kernelcache_sha256"] = self.data["profiles"]["upstream"]["digests"]["kernelcache_sha256"]
        self.reject("abi.kernelcache_conflict")

    def test_dropped_abi_row(self):
        self.data["abi_declarations"]["sheng"].popitem()
        self.reject("abi.coverage")

    def test_gitlinks_are_commits_not_repository_names(self):
        self.data["modules"]["prelink"]["url"] = "https://github.com/myendless1/XnuPrelink.git"
        self.reject("module.drift")

    def test_no_cross_device_promotion(self):
        self.data["issue_board"]["name"] = "jinghu"
        self.reject("issue.wrong_board")

    def test_public_example_is_not_device_evidence(self):
        self.data["public_jinghu"]["verification"]["boot_tested"] = True
        self.reject("directory.unsubstantiated_promotion")

    def test_android_memtotal_cannot_be_substituted(self):
        self.data["public_jinghu"]["reported_android_memtotal_kib"] += 1
        self.reject("evidence.projection_drift")

    def test_memory_blob_drift(self):
        self.data["memory_patches"]["candidate"][audit.OUTSIDE] = "b" * 40
        self.reject("memory.patch_drift")

    def test_memory_order_drift(self):
        self.data["adoption_after_exclusion"] = False
        self.reject("memory.patch_drift")

    def test_hole_corrects_only_accounting(self):
        span = 8 << 30
        for diff in (1, 4096, 16384, 1 << 30):
            self.assertEqual(audit.booter_counter(span, span - diff), 0)
            self.assertEqual(audit.booter_counter(span, span + diff), diff)
        self.assertEqual(audit.booter_counter(span, span), 0)
        self.assertIsNone(audit.booter_counter(span, 0))
        self.assertIsNone(audit.booter_counter(span, None))
        self.assertEqual(audit.booter_counter(1, 2**64 - 1), 2**64 - 2)
        self.assertFalse(audit.compare(self.data)["memory"]["bank2_supported_by_outside_patch"])

    def test_invalid_counter_inputs(self):
        for span, actual in [(False, 1), (1, False), (0, 5), (-1, 5), (3, -1), (5, 1.0),
                             (2**64, 1), (3, 2**64)]:
            with self.subTest(span=span, actual=actual), self.assertRaises(ValueError):
                audit.booter_counter(span, actual)

    def test_index_cannot_treat_text_as_gitlink(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root.joinpath("refs", *audit.PINS["candidate"])
            path.mkdir(parents=True)
            line = f"100644 blob {'a' * 40}\tmodule\n"
            (path / ".index").write_text(line, encoding="utf8")
            snapshot = audit.Snapshot(root, "candidate")
            with self.assertRaisesRegex(ValueError, "index.type"):
                snapshot.oid("module", link=True)
            (path / "module").write_text("changed", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "index.blob_mismatch"):
                snapshot.source("module")
            (path / ".index").write_text(line * 2, encoding="utf8")
            with self.assertRaisesRegex(ValueError, "index.invalid"):
                audit.Snapshot(root, "candidate")

    def test_cli_no_cache_and_blocked_exit(self):
        with patch.object(audit, "project", side_effect=AssertionError("must stay offline")), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(audit.main([]), 0)
            self.assertEqual(audit.main(["--require-target"]), 2)

    def test_bad_cache_replaces_old_report(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(audit, "ROOT", Path(temp)), \
                patch.object(audit, "project", return_value={}), contextlib.redirect_stdout(io.StringIO()):
            output = Path(temp) / "reports/osdelta/summary.json"
            self.assertEqual(audit.main(["--report"]), 0)
            self.assertEqual(audit.parse_json(output.read_bytes())["evidence"], "host-verified")
            self.assertEqual(audit.main(["--report", "--check-cache"]), 2)
            current = audit.parse_json(output.read_bytes())
            self.assertEqual(current["evidence"], "invalid")
            self.assertEqual(current["blocked"], ["cache.projection_mismatch"])
            self.assertNotIn("profiles", current)
            self.assertNotIn("host-verified", output.with_suffix(".md").read_text(encoding="utf8"))

    def test_duplicate_json_is_invalid(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            bad = Path(temp) / "bad.json"
            bad.write_bytes(b'{"pins":{},"pins":{}}')
            with patch.object(audit, "FIXTURE", bad):
                self.assertEqual(audit.main([]), 2)


if __name__ == "__main__":
    unittest.main()
