"""Portable checks for CPU-only patch projections and an isolated inspection board."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import kernel_series as ks


class LayeredSeries(unittest.TestCase):
    def setUp(self):
        self.doc = ks.read_board()[0]
        self.inputs = [(key, {}) for key in ks.CONFIGS + [ks.PRIMARY]]
        self.table = {"candidate": {"patches/one.patch": ("100644", "blob", "a" * 40)}}
        self.layer = ("arch", "candidate", "patches/x", "../one.patch")
        self.path = ks.CPU_FILES[1]
        self.text = {self.path: ["lead", "old", "tail"]}
        self.delta = f"--- a/{self.path}\n+++ b/{self.path}\n@@ -2 +2 @@\n-old\n+new\n"

    def test_no_source_check_preserves_guard(self):
        r = ks.inspect()
        self.assertFalse(r["source_checked"])
        self.assertFalse(r["parser_replayed"])
        self.assertEqual(r["patches_written"], 0)
        self.assertTrue(r["example"])
        self.assertFalse(r["bootable"])
        self.assertFalse(r["build_scripts_executed"])

    def test_old_board_has_no_new_series(self):
        self.assertNotIn("kernel", ks.dry.read_sample(ks.dry.DEVICE)[0])
        self.assertEqual(len(self.doc["kernel"]["patch_series"]), 3)
        self.assertEqual(self.doc["kernel"]["config_fragments"], ks.CONFIGS)

    def test_merged_lists_must_be_explicit(self):
        for key in ("config_fragments", "patch_series"):
            for bad in ([], [self.doc["kernel"][key][1]], list(reversed(self.doc["kernel"][key]))):
                sample = deepcopy(self.doc)
                sample["kernel"][key] = bad
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "board.order"):
                    ks.check_board(sample)

    def test_wrong_abi_and_no_package_fallback(self):
        self.doc["board"]["os_profile"] = ks.osdelta.BETA
        with self.assertRaisesRegex(ValueError, "board.target"):
            ks.check_board(self.doc)
        self.doc["board"]["os_profile"] = ks.FINAL
        self.doc["package"]["defconfig"][ks.FINAL] = ks.dry.PRIMARY
        with self.assertRaisesRegex(ValueError, "board.input"):
            ks.check_board(self.doc)

    def test_board_remains_inspection_only(self):
        for bad in (False, 1, "true"):
            self.doc["board"]["example"] = bad
            with self.assertRaisesRegex(ValueError, "board.example"):
                ks.check_board(self.doc)
        with self.assertRaisesRegex(ValueError, "board.scope"):
            ks.check_board({**self.doc, "payload": {}})

    def test_deduplicated_equal_options(self):
        self.inputs[0][1]["CPU"] = True
        self.inputs[1][1]["CPU"] = True
        self.assertEqual(ks.fragments(self.inputs)["repeated_same_value"], ["CPU"])
        for bad in [1, False, "y"]:
            self.inputs[1][1]["CPU"] = bad
            with self.assertRaisesRegex(ValueError, "fragments.conflict"):
                ks.fragments(self.inputs)

    def test_injected_page_setting(self):
        self.inputs[3][1]["XNU_ARM64_16K_PAGES"] = False
        with self.assertRaisesRegex(ValueError, "fragments.page_override"):
            ks.fragments(self.inputs)

    def test_config_order(self):
        with self.assertRaisesRegex(ValueError, "fragments.order"):
            ks.fragments(self.inputs[::-1])

    def test_safe_cross_layer_path(self):
        self.assertEqual(ks.entry("arch:../../../patches/one.patch", "candidate", "other"),
                         ("candidate", "patches/one.patch"))
        self.assertEqual(ks.entry("soc:patches/xnu/draft.patch", "device", "patches/xnu"),
                         ("soc", "patches/xnu/draft.patch"))
        self.assertEqual(ks.listing(" # comment\n one.patch\n \n"), ["one.patch"])

    def test_bad_path_never_becomes_local_file(self):
        for path in ("/outside.patch", "../out.patch", "arch:../../../../out.patch",
                     "soc:../other.patch", "device:bad.patch", "x:bad.patch",
                     "C:\\path.patch", "file.sh", "file.patch;other", "x\x00.patch"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                ks.entry(path, "candidate", "")

    def test_missing_or_non_regular_git_entry(self):
        for item in (None, ("120000", "blob", "a" * 40), ("160000", "commit", "a" * 40),
                     ("100644", "blob", "X" * 40)):
            self.table["candidate"]["patches/one.patch"] = item
            with self.assertRaisesRegex(ValueError, "series.missing_blob"):
                ks.ordered([self.layer], self.table)

    def test_same_file_via_different_relative_names(self):
        self.assertEqual(len(ks.ordered([self.layer], self.table)), 1)
        repeated = ("os", "candidate", "", "arch:../../../patches/one.patch")
        with self.assertRaisesRegex(ValueError, "series.duplicate"):
            ks.ordered([self.layer, repeated], self.table)

    def test_in_memory_projection_never_mutates_original(self):
        updated, result = ks.context_check(self.text, self.delta)
        self.assertEqual(result, {"compatible": True, "matched": 1})
        self.assertEqual(updated[self.path], ["lead", "new", "tail"])
        self.assertEqual(self.text[self.path], ["lead", "old", "tail"])
        _, second = ks.context_check(updated, self.delta)
        self.assertFalse(second["compatible"])
        self.assertEqual(second["reason"], "context_missing")

    def test_no_partial_projection_on_late_failure(self):
        result, check = ks.context_check(self.text, self.delta * 2)
        self.assertIs(result, self.text)
        self.assertEqual(check["matched_before_conflict"], 1)

    def test_ambiguous_preimage(self):
        result, check = ks.context_check({self.path: ["old", "old"]}, self.delta)
        self.assertEqual(check["reason"], "ambiguous")
        self.assertEqual(result[self.path], ["old", "old"])

    def test_other_sources_are_out_of_scope(self):
        with self.assertRaisesRegex(ValueError, "hunk.no_cpu_evidence"):
            ks.context_check(self.text, self.delta.replace(self.path, "other/ignored.c"))
        with self.assertRaisesRegex(ValueError, "hunk.truncated"):
            ks.context_check(self.text, self.delta.replace("@@ -2 +2 @@", "@@ -2,3 +2 @@"))

    def test_failed_check_clears_stale_result(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(ks, "OUTPUT", Path(directory)), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(ks.main([]), 0)
            self.assertEqual(ks.main(["--require-target"]), 2)
            with patch.object(ks, "BOARD", Path(directory)):
                self.assertEqual(ks.main([]), 2)
            current = ks.parse_json((Path(directory) / "offline.json").read_bytes())
            self.assertEqual(current["status"], "invalid")
            self.assertNotIn("sample_sha256", current)


if __name__ == "__main__":
    unittest.main()
