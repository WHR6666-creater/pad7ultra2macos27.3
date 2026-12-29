"""No Mach calls, cached vendor sources, reference trees, firmware, or hardware required."""
import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import vm_display as audit
from tools import vm_display_model as vm
from tools import vm_display_sources as source


def fake_demo():
    cases = {}
    for label in audit.LABELS:
        unit = int(label.split("-")[0])
        row = {"candidate_bytes": 2*vm.GIB, "bank_bytes": {"Bank0": vm.GIB, "Bank1": vm.GIB, "Bank2": 0},
               "page_totals": {str(unit): 2*vm.GIB}}
        if label.endswith("-full"):
            held, free = 1088*vm.MIB, 128*vm.MIB
            row["accounting"] = {"managed_bytes": held, "managed_pages": held // unit,
                "free_pages": free // unit, "nonfree_pages": (held - free) // unit, "free_bytes": free,
                "managed_by_bank": {"Bank0": 64*vm.MIB, "Bank1": vm.GIB, "Bank2": 0},
                "candidate_minus_managed_bytes": 2*vm.GIB - held}
        cases[label] = row
    return {"kind": "synthetic", "status": "synthetic-only", "device_verified": False,
            "boot_authorized": False, "provenance_proven": False, "authorized_increment_bytes": 0,
            "runtime_free_bytes": None, "xnu_owned_bytes": None, "handoff_candidate_bytes": None, "cases": cases}


class Coverage(unittest.TestCase):
    def test_layout_widths_and_inventory(self):
        self.assertEqual(vm.COUNTS, (24, 38, 40, 62))
        seen = set()
        for n, count, size in zip(vm.COUNTS, (15, 24, 25, 36), (96, 152, 160, 248)):
            data = vm.coverage(n, n)
            self.assertEqual(data["returned_bytes"], size)
            self.assertEqual(len(data["included"]), count)
            self.assertLess(seen, set(data["included"]))
            seen = set(data["included"])
        self.assertEqual(seen, set(vm.FIELDS))

    def test_revision_cutpoints(self):
        for requested in range(24, 68):
            expected = max(v for v in vm.COUNTS if v <= requested)
            self.assertEqual(vm.coverage(requested, expected)["returned_words"], expected)
        self.assertTrue(vm.coverage(104, 62)["oversized_request"])
        self.assertFalse(vm.coverage(62, 62)["oversized_request"])

    def test_bad_word_counts(self):
        for a, b in ((23, 24), (36, 36), (39, 24), (61, 62), (104, 104), (62, 248),
                     (False, 24), (62, 62.0), (-1, 24), (2**32, 62)):
            with self.subTest(count=(a, b)), self.assertRaises(ValueError):
                vm.coverage(a, b)

    def test_missing_fields_are_unknown(self):
        for rev in range(4):
            result = vm.interpret(vm.example(4096, rev))
            v = result["overlapping_views_bytes"]
            self.assertEqual(v["compressor_page_count"] is None, rev < 1)
            self.assertEqual(v["swapped_count"] is None, rev < 2)
            self.assertEqual(result["compressed_tag_storage_bytes"] is None, rev < 3)

    def test_coverage_cannot_extend_or_shrink_by_filling_zeros(self):
        first = vm.example(4096, 0)
        first["fields"]["compressor_page_count"] = 0
        with self.assertRaisesRegex(ValueError, "sample.fields"):
            vm.interpret(first)
        last = vm.example(4096)
        last["fields"].pop("speculative_count")
        with self.assertRaisesRegex(ValueError, "sample.fields"):
            vm.interpret(last)

    def test_counter_width_and_units(self):
        for key, bad in (("free_count", 1 << 32), ("purges", 1 << 64), ("active_count", -2),
                         ("swapouts", False), ("swapped_count", 1 << 56)):
            frame = vm.example(4096)
            frame["fields"][key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                vm.interpret(frame)

    def test_tag_bytes_and_lifetime_not_page_scaled(self):
        for unit in vm.PAGES:
            data = vm.example(unit)
            data["fields"]["compressed_tag_storage_bytes"] = 127
            data["fields"]["compressions"] = vm.U64
            result = vm.interpret(data)
            self.assertEqual(result["compressed_tag_storage_bytes"], 127)
            self.assertEqual(result["cumulative_counts"]["compressions"], vm.U64)
            self.assertNotIn("compressions", result["overlapping_views_bytes"])

    def test_page_sizes_and_decimal_boundary(self):
        self.assertEqual(vm.size(2621440, 4096), 10*vm.GIB)
        self.assertEqual(vm.size(655360, 16384), 10*vm.GIB)
        self.assertEqual(10*vm.GIB - 10*10**9, 737418240)
        for bad in (0, 8192, True, "4096", 16384.0):
            with self.assertRaisesRegex(ValueError, "page_unit"):
                vm.size(1, bad)

    def test_fixture_must_be_synthetic(self):
        for bad in ({"kind": "capture"}, {"boot": "actual"}, {"flavor": "HOST_VM_INFO"}, {"extra": True}):
            with self.subTest(values=bad), self.assertRaisesRegex(ValueError, "sample.scope"):
                vm.interpret({**vm.example(4096), **bad})


class ViewsAndTime(unittest.TestCase):
    def setUp(self):
        self.before = vm.example(4096)
        self.after = deepcopy(self.before)
        self.after["read_ns"] += 10000
        self.after["sample_ns"] += 10000

    def test_speculative_already_counted(self):
        for unit in vm.PAGES:
            observed = vm.interpret(vm.example(unit))
            self.assertEqual(observed["overlapping_views_bytes"]["free_count"], 1280*vm.MIB)
            self.assertEqual(observed["free_excluding_speculative_bytes"], 768*vm.MIB)
            self.assertIsNone(observed["available_to_apps_bytes"])
            self.assertIsNone(observed["managed_bytes_from_host_fields"])

    def test_repeated_addition_false_capacity(self):
        for unit in vm.PAGES:
            sample = vm.demonstration(unit)
            self.assertEqual(sample["known_disjoint_example_bytes"], 9984*vm.MIB)
            self.assertEqual(sample["invalid_sum_counting_speculative_twice_bytes"], 10496*vm.MIB)
            self.assertTrue(sample["invalid_sum_would_cross_10_gib"])
            self.assertIsNone(sample["observed_stable_capacity_bytes"])

    def test_compressed_resident_and_logical_pages_are_different(self):
        sample = vm.interpret(self.before)
        views = sample["overlapping_views_bytes"]
        self.assertEqual(views["compressor_page_count"], 512*vm.MIB)
        self.assertEqual(views["total_uncompressed_pages_in_compressor"], 1536*vm.MIB)
        self.assertIsNone(sample["stable_capacity_bytes"])

    def test_backing_views_include_speculation_in_constructed_partition(self):
        views = vm.interpret(self.before)["overlapping_views_bytes"]
        self.assertEqual(views["internal_page_count"] + views["external_page_count"],
                         views["active_count"] + views["inactive_count"] + views["speculative_count"])
        # A partial, non-atomic observation is not rejected solely on the basis of that example.
        self.before["fields"]["external_page_count"] -= 1
        self.assertIsNone(vm.interpret(self.before)["managed_bytes_from_host_fields"])

    def test_negative_free_residual_refused(self):
        self.before["fields"]["speculative_count"] = self.before["fields"]["free_count"] + 1
        with self.assertRaisesRegex(ValueError, "incoherent_free_subset"):
            vm.interpret(self.before)

    def test_repetition_does_not_determine_cache_status(self):
        fresh = vm.differences(self.before, self.after)
        self.assertTrue(fresh["eligible"])
        self.assertEqual(fresh["free_count_delta_bytes"], 0)
        for origin in ("unverified", "cached-instrumented"):
            self.after["origin"] = origin
            result = vm.differences(self.before, self.after)
            self.assertFalse(result["eligible"])
            self.assertIsNone(result["free_count_delta_bytes"])

    def test_unknown_even_after_a_long_delay_or_new_value(self):
        self.after.update(origin="unverified", sample_ns=None, read_ns=10**14)
        self.after["fields"]["free_count"] += 40
        self.assertEqual(vm.interpret(self.after)["freshness"], {"age_ns": None, "state": "unknown"})
        self.assertFalse(vm.differences(self.before, self.after)["eligible"])

    def test_bad_time_metadata(self):
        for origin, read, sample in (("fresh-instrumented", 50, None), ("unverified", 10, 20),
                                     ("cached-instrumented", False, 0), ("invalid", 22, 2)):
            with self.assertRaises(ValueError):
                vm.freshness(origin, read, sample)

    def test_cross_boot_clock_unit_coverage_and_request_mismatch(self):
        for fields, code in (({"boot": "demo-02"}, "different_boot"), ({"sample_ns": 1}, "non_increasing_time"),
                             ({"requested_words": 104}, "outside_known_request_size")):
            self.assertEqual(vm.differences(self.before, {**self.after, **fields})["reason"], code)
        for row in (vm.example(16384), vm.example(4096, 1)):
            self.assertEqual(vm.differences(self.before, row)["reason"], "coverage_or_unit_change")

    def test_cumulative_reset_invalidates_delta(self):
        self.after["fields"]["compressions"] -= 1
        self.assertEqual(vm.differences(self.before, self.after)["reason"], "counter_reset_or_incoherent")

    def test_revision_zero_compression_missing(self):
        first = vm.example(16384, 0)
        later = dict(first, read_ns=20_000_000_000, sample_ns=20_000_000_000)
        self.assertIsNone(vm.differences(first, later)["compression_event_delta"])

    def test_same_bytes_at_two_page_sizes(self):
        for unit in vm.PAGES:
            pair = vm.demonstration(unit)["fresh_pair"]
            self.assertEqual(pair["free_count_delta_bytes"], -256*vm.MIB)
            self.assertEqual(pair["compression_event_delta"], 300)


class DemoAndMode(unittest.TestCase):
    def test_partial_reports_never_backfilled(self):
        demo = audit.review_demo(fake_demo())
        self.assertFalse(demo["host_vm_info64_semantics_established"])
        self.assertIsNone(demo["actual_free_bytes"])
        for row in demo["examples"]:
            expected = 128*vm.MIB if row["case"].endswith("-full") else None
            self.assertEqual(row["free_bytes"], expected)

    def test_missing_and_drifted_demo(self):
        for label in ("missing", "bank", "units", "coverage", "scope", "mixed"):
            data = fake_demo()
            row = data["cases"]["4096-early-full"]
            if label == "missing":
                del data["cases"]["4096-early-handoff"]
            elif label == "bank":
                row["bank_bytes"]["Bank2"] = 4096
            elif label == "units":
                row["accounting"]["free_bytes"] += 1
            elif label == "coverage":
                data["cases"]["4096-early-handoff"]["accounting"] = row["accounting"]
            elif label == "scope":
                data["kind"] = "device"
            else:
                row["accounting"]["managed_pages"] //= 4
            with self.subTest(failure=label), self.assertRaises(ValueError):
                audit.review_demo(data)

    def test_ordered_six_only(self):
        self.assertEqual(tuple(source.SLOTS), (75, 123, 143, 159, 160, 162))
        self.assertEqual(set(source.XNU), {"host", "info", "stat", "types", "resident", "page"})

    def test_unrecognized_host_layout_refused(self):
        with self.assertRaisesRegex(ValueError, "layout.types"):
            source.layout("", "", "typedef int integer_t;")
        with self.assertRaisesRegex(ValueError, "layout.structure"):
            source.layout("", "", "typedef int integer_t; typedef __darwin_natural_t natural_t;")

    def test_no_refs_for_default_command(self):
        with patch.object(audit, "read_bytes", side_effect=AssertionError("input opened")):
            report = audit.audit()
        for name in ("runtime_free_bytes", "managed_device_bytes", "stable_usable_device_bytes"):
            self.assertIsNone(report[name])
        self.assertFalse(report["device_accessed"] or report["capacity_verified"] or report["boot_authorized"])
        self.assertFalse(report["authorized_increment_bytes"])

    def test_cli_guard_and_stale_report(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(audit, "OUT", Path(temp)), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(audit.main(["--require-target"]), 2)
            path = Path(temp) / "sources.json"
            path.write_text('{"status":"stale"}', "utf8")
            with patch.object(source, "audit_sources", side_effect=OSError("private path")):
                self.assertEqual(audit.main(["--sources"]), 2)
            result = json.loads(path.read_bytes())
            self.assertEqual(result["status"], "invalid")
            self.assertFalse(result["capacity_verified"])
            self.assertNotIn("private path", str(result))


if __name__ == "__main__":
    unittest.main()
