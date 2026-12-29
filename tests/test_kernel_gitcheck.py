"""No repository, Git process or upstream source needed for these tests."""
import contextlib
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import kernel_gitcheck as g

CASE = g.Shape("counter", 10, 500, 6, 512, 11, 3, 3, 13)
STAMP = b"Checking patch bsd/vm/vm_unix.c...\n"


class LineRules(unittest.TestCase):
    def test_two_offsets_are_independent(self):
        info = g.interpret(CASE, 505)
        self.assertEqual(info["strict_delta_error"], -1)
        self.assertEqual(info["offset_from_new_hint"], -7)
        self.assertEqual(info["implied_preceding_input_shift"], -8)
        self.assertEqual(info["new_if_coordinates_consistent"], 513)
        self.assertEqual(g.first_exact(1000, CASE, [505]), 505)

    def test_consistent_metadata_can_have_a_shift(self):
        h = replace(CASE, new_start=513)
        self.assertEqual(h.delta_error, 0)
        self.assertEqual(g.interpret(h, 505)["offset_from_new_hint"], -8)

    def test_bad_metadata_can_have_an_exact_hint(self):
        self.assertEqual(g.first_exact(1000, CASE, [512]), 512)
        self.assertEqual(g.interpret(CASE, 512)["strict_delta_error"], -1)
        self.assertEqual(g.interpret(CASE, 512)["offset_from_new_hint"], 0)

    def test_no_match_no_fallback(self):
        self.assertIsNone(g.first_exact(1000, CASE, []))

    def test_exact_before_nearest(self):
        self.assertEqual(g.first_exact(1000, CASE, [500, 518, 512]), 512)
        self.assertEqual(g.first_exact(1000, CASE, [500, 519]), 519)
        self.assertEqual(g.first_exact(1000, CASE, [505, 526]), 505)

    def test_equal_distance_prefers_later_line(self):
        for positions in ([502, 522], [522, 502]):
            self.assertEqual(g.first_exact(1000, CASE, positions), 522)

    def test_hint_beyond_file_is_bounded(self):
        self.assertEqual(g.first_exact(40, CASE, [4, 35]), 35)

    def test_out_of_scope_boundaries_rejected(self):
        for h in (replace(CASE, old_start=1), replace(CASE, leading=0),
                  replace(CASE, trailing=0), replace(CASE, new_start=0)):
            with self.assertRaisesRegex(ValueError, "search.scope"):
                g.first_exact(1000, h, [505])

    def test_invalid_positions(self):
        for hits in ([0], [5, 5], [996], [True], [1.0]):
            with self.assertRaisesRegex(ValueError, "search.positions"):
                g.first_exact(1000, CASE, hits)
        for n in (13, 0, True):
            with self.assertRaisesRegex(ValueError, "shape.match"):
                g.interpret(CASE, n)

    def test_marker_count_resets_per_file(self):
        # Empty marker rows model the header arithmetic only.
        stream = ("+++ b/x\n@@ -10,2 +10,3 @@\n \n+\n \n"
                  "@@ -40,2 +40,3 @@\n \n+\n \n"
                  "+++ b/y\n@@ -5,2 +5,3 @@ caption\n \n+\n \n")
        a, b, c = g.shapes(stream, {"x", "y"})
        self.assertEqual((a.net, a.leading, a.trailing), (1, 1, 1))
        self.assertEqual((b.previous_delta, b.delta_error), (1, -1))
        self.assertEqual((c.previous_delta, c.delta_error), (0, 0))

    def test_bad_counts_are_different_from_bad_positions(self):
        for fragment in ("@@ -10,2 +10,4 @@\n \n+\n \n", "@@ -4,2 +4,2 @@\n \n \n",
                         "@@ -4,2 +4,2 @@\n \n+\n \n", "@@ -1,0 +1 @@\n+\n",
                         "@@ -3,5 +9 @@\n", "@@ bad\n", "@@ -3 +3 @@\n-\n+"):
            with self.subTest(header=fragment), self.assertRaises(ValueError):
                list(g.shapes("+++ b/x\n" + fragment, {"x"}))

    def test_out_of_scope_name_never_opened(self):
        self.assertEqual(list(g.shapes("+++ b/other/counter\n@@ unsupported\n", {"counter"})), [])


class CheckGuard(unittest.TestCase):
    def test_arguments_are_closed(self):
        with patch.object(g.subprocess, "run", side_effect=AssertionError("unexpected process")):
            for command in (("apply",), ("apply", "--check", "-"), ("apply", "--check", "--verbose", "-"),
                            ("checkout", "x"), ("status",)):
                with self.assertRaisesRegex(ValueError, "git.arguments"):
                    g.invoke(command, g.ROOT, {}, b"arbitrary input")
            with self.assertRaisesRegex(ValueError, "git.folder"):
                g.invoke(("version", "--build-options"), g.ROOT, {})

    def test_git_environment_is_child_only(self):
        with patch.dict(os.environ, {"GIT_DIR": "test", "GIT_INDEX_FILE": "test", "GIT_CONFIG_COUNT": "8"}):
            env = g.git_environment()
            self.assertEqual(os.environ["GIT_DIR"], "test")
            self.assertFalse(set(env) & {"GIT_DIR", "GIT_INDEX_FILE", "GIT_CONFIG_COUNT"})
            self.assertEqual(env["GIT_CEILING_DIRECTORIES"], str(g.OUTPUT))
            self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.devnull)

    def test_measurement_must_match_reported_offset(self):
        result = SimpleNamespace(stdout=b"", returncode=0, stderr=STAMP)
        self.assertEqual(g.observe(result, 500, 500), 0)
        with self.assertRaisesRegex(ValueError, "control.search_order"):
            g.observe(result, 500, 493)
        result.stderr += b"Hunk #1 succeeded at 493 (offset -7 lines).\n"
        self.assertEqual(g.observe(result, 500, 493), -7)
        with self.assertRaisesRegex(ValueError, "control.search_order"):
            g.observe(result, 500, 494)
        with self.assertRaisesRegex(ValueError, "control.unexpected_shift"):
            g.observe(result, 500, 500)

    def test_rejection_requires_context_failure(self):
        result = SimpleNamespace(stdout=b"", returncode=1, stderr=STAMP + b"error: patch does not apply")
        self.assertIsNone(g.observe(result, 500, None))
        result.returncode = 128
        with self.assertRaisesRegex(ValueError, "control.rejection"):
            g.observe(result, 500, None)
        result.returncode = 1
        result.stderr = STAMP + b"some other error"
        with self.assertRaisesRegex(ValueError, "control.rejection"):
            g.observe(result, 500, None)

    def test_missing_check_marker_is_not_pass(self):
        with self.assertRaisesRegex(ValueError, "control.output"):
            g.observe(SimpleNamespace(stdout=b"", stderr=b"", returncode=0), 500, 500)

    def test_offline_never_launches_or_opens_sources(self):
        with patch.object(g, "route", side_effect=AssertionError("unexpected cache access")), \
             patch.object(g, "invoke", side_effect=AssertionError("unexpected process")):
            result = g.audit()
        self.assertEqual(result["status"], "synthetic")
        self.assertIsNone(result["strict_subset_consistent"])
        self.assertFalse(result["target_ready"] or result["source_checked"] or result["host_git_invoked"])

    def test_cli_strict_exit_and_invalid_replacement(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(g, "OUTPUT", Path(folder)), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(g.main([]), 0)
            self.assertEqual(g.main(["--require-clean"]), 2)
            path = Path(folder) / "git-check.json"
            path.write_text('{"status":"prior"}', encoding="utf8")
            with patch.object(g, "route", side_effect=OSError("test path")):
                self.assertEqual(g.main(["--git-check"]), 2)
            result = json.loads(path.read_bytes())
            self.assertEqual(result["status"], "invalid")
            self.assertFalse(result["slot_146_verified_by_git"])
            self.assertNotIn("test path", str(result))


if __name__ == "__main__":
    unittest.main()
