"""Synthetic tests only. No Git cache, Apple source, compiler or device needed."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import kernel_memory as km


def diff(body, name="x"):
    return f"--- a/{name}\n+++ b/{name}\n" + body


def parse(text):
    return km.sections(text, ("x", "y"))


def match(source, hunk):
    seed = {"x": km.tokens(source)}
    updated, report = km.compare(seed, parse(diff(hunk)))
    return seed, updated, report


class MemoryFingerprints(unittest.TestCase):
    def test_exact_unique_preserves_whitespace(self):
        seed, updated, check = match("p\n \ta \nb\n", "@@ -1,2 +1,2 @@ label\n- \ta \n+c\n b\n")
        self.assertEqual(updated["x"], km.tokens("p\nc\nb\n"))
        self.assertEqual(seed["x"], km.tokens("p\n \ta \nb\n"))
        self.assertTrue(check["consistent"])
        self.assertEqual(check["events"][0]["shift_from_header"], 1)

    def test_whitespace_change_is_missing(self):
        seed, updated, check = match("a \n", "@@ -1 +1 @@\n-a\n+b\n")
        self.assertIs(updated, seed)
        self.assertEqual(check["events"][0]["state"], "missing")

    def test_repeated_requires_both_anchors(self):
        _, updated, check = match("a\nb\na\n", "@@ -3 +3 @@\n-a\n+c\n")
        self.assertEqual(updated["x"], km.tokens("a\nb\nc\n"))
        self.assertEqual(check["events"][0]["candidate_lines"], [1, 3])
        self.assertEqual(check["events"][0]["state"], "repeated_at_dual_anchor")

    def test_nearest_or_one_matching_anchor_is_insufficient(self):
        for header in ("-2 +2", "-2 +3", "-3 +2"):
            with self.subTest(header=header):
                seed, updated, check = match("a\nb\na\n", f"@@ {header} @@\n-a\n+c\n")
                self.assertIs(seed, updated)
                self.assertEqual(check["events"][0]["state"], "ambiguous")

    def test_prior_insertion_changes_live_anchor(self):
        hunk = "@@ -1 +1,2 @@\n a\n+b\n@@ -4 +5 @@\n-x\n+c\n"
        _, updated, check = match("a\nx\nq\nx\n", hunk)
        self.assertEqual(updated["x"], km.tokens("a\nb\nx\nq\nc\n"))
        self.assertEqual(check["events"][1]["candidate_lines"], [3, 5])

    def test_deletion_reduces_live_anchor(self):
        hunk = "@@ -1,2 +1 @@\n-a\n b\n@@ -5 +4 @@\n-x\n+c\n"
        _, updated, check = match("a\nb\nx\nq\nx\n", hunk)
        self.assertEqual(updated["x"], km.tokens("b\nx\nq\nc\n"))
        self.assertEqual(check["events"][1]["header_delta_error"], 0)

    def test_unique_with_bad_header_causes_atomic_rollback(self):
        hunk = "@@ -1 +1,2 @@\n a\n+b\n@@ -3 +3 @@\n-x\n+c\n"
        seed, updated, check = match("a\nq\nx\n", hunk)
        self.assertIs(seed, updated)
        self.assertFalse(check["consistent"])
        self.assertEqual(check["fingerprints_matched"], 2)
        self.assertEqual(check["events"][1]["header_delta_error"], -1)

    def test_blocked_sibling_and_other_file_diagnostic(self):
        seed = {"x": km.tokens("a\nb\n"), "y": km.tokens("b\n")}
        hunks = parse(diff("@@ -1 +1 @@\n-z\n+c\n@@ -2 +2 @@\n-b\n+q\n")
                      + diff("@@ -1 +1 @@\n-b\n+f\n", "y"))
        updated, check = km.compare(seed, hunks)
        self.assertIs(seed, updated)
        self.assertEqual([e["state"] for e in check["events"]], ["missing", "blocked_by_predecessor", "unique"])

    def test_no_match_with_previous_replacement(self):
        _, _, check = match("a\nd\n", "@@ -1 +1 @@\n-a\n+b\n@@ -2 +2 @@\n-b\n+c\n")
        self.assertEqual(check["events"][1]["state"], "overlapping_actual_ranges")
        self.assertFalse(check["consistent"])

    def test_empty_and_broken_hunks_rejected(self):
        cases = ["", "@@", "@@ -0 +1 @@\n-a\n+b\n", "@@ -1,0 +1 @@\n+b\n",
                 "@@ -1,8192 +1 @@\n-a\n+b\n", "@@ -1 +1 @@\n-a\n",
                 "@@ -1 +1 @@\n-a\n+b\n+c\n", "@@ -1 +1 @@\n-a\n+a\n",
                 "@@ -1 +1 @@\n-a\n+b\n\\ No newline at end of file\n",
                 "@@ -1 +1 @@\n-a\n+b\n@@ -1 +1 @@\n-b\n+c\n",
                 "@@ -1 +1 @@\r\n-a\r\n+b\r\n", "@@ -1 +1 @@\n-a\n+b"]
        for item in cases:
            with self.subTest(item=item), self.assertRaises(ValueError):
                parse(diff(item))

    def test_pair_paths_and_duplicates(self):
        valid = diff("@@ -1 +1 @@\n-a\n+b\n")
        for item in (valid.replace("a/x", "a/../x"), valid.replace("b/x", "b/y"), valid + valid,
                     valid.replace("b/x", "/dev/null"), valid[8:], valid.replace("/x", "/z")):
            with self.subTest(item=item), self.assertRaises(ValueError):
                parse(item)

    def test_no_diff_basename_alias(self):
        text = diff("@@ -1 +1 @@\n-f\n+g\n", km.SPTM) + diff("@@ -1 +1 @@\n-a\n+b\n", km.PMAP)
        accepted = km.sections(text, (km.PMAP,))
        self.assertEqual([h.path for h in accepted], [km.PMAP])
        self.assertEqual(accepted[0].before, km.tokens("a\n"))

    def test_supports_timestamp_headers_and_plus_source(self):
        text = diff("@@ -1 +1 @@\n--- a\n+++ b\n").replace("/x\n", "/x\t2026-01-01\n")
        self.assertEqual(parse(text)[0].after, km.tokens("++ b\n"))

    def test_rejected_patch_cannot_seed_next(self):
        sequence = {10: parse(diff("@@ -1 +1 @@\n-a\n+b\n@@ -2 +2 @@\n-d\n+e\n")),
                    20: parse(diff("@@ -1 +1 @@\n-b\n+c\n"))}
        checks, failed = km.project({"x": km.tokens("a\nq\n")}, sequence)
        self.assertEqual(failed, [10, 20])
        self.assertTrue(checks[20]["diagnostic_after_rollback"])
        self.assertEqual(checks[20]["events"][0]["state"], "missing")

    def test_omission_demonstrates_dependency(self):
        seed = {"x": km.tokens("a\nq\n")}
        sequence = {10: parse(diff("@@ -1 +1 @@\n-a\n+b\n")), 20: parse(diff("@@ -1 +1 @@\n-b\n+c\n"))}
        self.assertEqual(km.project(seed, sequence)[1], [])
        self.assertEqual(km.project(seed, sequence, (10,))[1], [20])
        with self.assertRaises(ValueError):
            km.project(seed, dict(reversed(sequence.items())))
        for omit in ((30,), (10, 20)):
            with self.assertRaises(ValueError):
                km.project(seed, sequence, omit)


class MemoryAudit(unittest.TestCase):
    def test_exact_scope(self):
        self.assertEqual(tuple(i for i in km.EXPECTED if i in km.FOCUS), km.FOCUS)
        self.assertEqual(sum(km.EXPECTED[i][1] for i in km.FOCUS), 56)
        self.assertEqual(sum(total for _, total in km.EXPECTED.values()), 95)
        self.assertEqual(len(set(km.FILES)), 15)
        self.assertFalse(set(km.FILES) & set(km.TYPES))

    def test_width_boundaries(self):
        for page, limit in ((4096, 1 << 20), (16384, 1 << 18)):
            case = km.page_width(page)
            self.assertEqual(case["ppnum_at_4_gib"], limit)
            prev, boundary, after, last = case["synthetic_examples"]
            self.assertFalse(prev["loss"])
            self.assertEqual(boundary["shift_then_widen_bytes"], 0)
            self.assertEqual(boundary["widen_then_shift_bytes"], 1 << 32)
            self.assertEqual(after["shift_then_widen_bytes"], page)
            self.assertEqual(last["widen_then_shift_bytes"], (2**32 - 1) * page)
        for invalid in (True, 8192, 4096.0, "4096", 0, None):
            with self.assertRaises(ValueError):
                km.page_width(invalid)

    def test_no_cache_needed_in_default_mode(self):
        with patch.object(km, "read_bytes", side_effect=AssertionError("unexpected access")):
            data = km.audit()
        self.assertEqual(data["status"], "synthetic")
        self.assertFalse(data["bootable"] or data["source_checked"] or data["full_series_verified"])
        self.assertIsNone(data["usable_gib"])
        self.assertFalse(data["bank_authorizations"])

    def test_bad_inventory_blocks_before_project(self):
        with patch.object(km, "source_files", return_value=({}, {})), \
             patch.object(km, "ordered_inputs", side_effect=AssertionError("unexpected access")), \
             self.assertRaisesRegex(ValueError, "xnu.inventory"):
            km.audit(True)

    def test_source_error_supersedes_previous_record(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(km, "OUTPUT", Path(folder)), \
             patch.object(km, "source_files", side_effect=FileNotFoundError("sensitive path")), \
             contextlib.redirect_stdout(io.StringIO()):
            dest = Path(folder) / "sources.json"
            dest.write_text('{"status":"prior"}', "utf8")
            self.assertEqual(km.main(["--sources"]), 2)
            data = json.loads(dest.read_text("utf8"))
            self.assertEqual(data["status"], "invalid")
            self.assertFalse(data["source_checked"])
            self.assertNotIn("sensitive", str(data))

    def test_cli_strict_mode_and_target_guard(self):
        with patch.object(km, "publish"), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(km.main([]), 0)
            self.assertEqual(km.main(["--require-clean"]), 2)
            self.assertEqual(km.main(["--require-target"]), 2)
            example = dict(km.audit(), status="source-findings", strict_subset_consistent=False)
            with patch.object(km, "audit", return_value=example):
                self.assertEqual(km.main(["--sources"]), 0)
                self.assertEqual(km.main(["--sources", "--require-clean"]), 2)


if __name__ == "__main__":
    unittest.main()
