"""Offline inputs and independent oracles. The MSVC differential run is an explicit CLI."""
from __future__ import annotations

import ctypes as ct
import unittest

from tools import outside_native as native
from tools import boot_session_demo as demos

M, G = native.M, native.G
PAGES = (4096, 16384)


class OutsideNative(unittest.TestCase):
    def test_normalized_layout(self):
        self.assertEqual((ct.sizeof(native.Span), ct.sizeof(native.Record), ct.sizeof(native.Summary),
                          native.Summary.runs.offset), (16, 80, 1096, 72))
        self.assertEqual(len(native.Summary().runs), 64)
        for p in PAGES:
            r, wire, nw, held, nh, managed, nm = native.normalize(native.case(
                p, [(2*p, 9*p)], [(2*p, 4*p)], 6*p, kept=[(5*p, 5*p+1)], limit=0))
            self.assertEqual((r.page_size, r.has_report_limit, r.report_limit_mib), (p, 1, 0))
            self.assertEqual((nw, nh, nm), (1, 1, 1))
            self.assertEqual((wire[0].size, held[0].size, managed[0].size), (7*p, 1, 2*p))

    def test_unrepresentable_sources_are_not_wrapped(self):
        for bad in (native.case(4096, [(8192, 4096)]),
                    native.case(4096, [(0, native.MAX+1)]),
                    native.case(4096, adopted_pages=native.MAX+1)):
            with self.assertRaises(ValueError):
                native.normalize(bad)

    def test_controls_cover_all_declared_boundaries(self):
        for page in PAGES:
            names = set()
            for name, values, good in native.fixed(page):
                with self.subTest(page=page, name=name):
                    self.assertNotIn(name, names)
                    names.add(name)
                    native.normalize(values)
                    self.assertEqual(native.reference(values) is not None, good)
            self.assertTrue({"slots-64-split", "slots-65-split", "slots-preserved", "aperture-round-wrap",
                             "managed-cross-hole", "too-many-managed", "cap-conflict"} <= names)

    def test_independent_enumeration_and_bad_counters(self):
        for page in PAGES:
            for key, values, expected in native.page_trials(page):
                with self.subTest(key=key):
                    self.assertEqual(native.reference(values), expected)
                    bad = dict(values[-1], refused_pages=values[-1]["refused_pages"]+1)
                    self.assertIsNone(native.reference((*values[:-1], bad)))

    def test_whole_entries_outside_dram_or_crossing_pa_are_ignored(self):
        for p in PAGES:
            wire = [(0, 2*p), (2*p, 4*p), (4*G-p, 4*G+p), (32*G, 33*G)]
            data = native.case(p, wire, [(2*p, 3*p)], 2*p, dram=(p, 12*G))
            totals, runs = native.reference(data)
            self.assertEqual(runs, [(2*p, 4*p)])
            self.assertEqual(totals["raw_bytes"], G+6*p)
            self.assertEqual(totals["ignored_bytes"], G+4*p)
            self.assertEqual(totals["adopted_bytes"], p)
            self.assertEqual(totals["refused_bytes"], p)

    def test_two_unaligned_bytes_withhold_two_pages(self):
        for p in PAGES:
            totals, runs = native.reference(native.case(p, [(0, 8*p)], eligible=6*p,
                                                        kept=[(2*p-1, 2*p+1)]))
            self.assertEqual(runs, [(0, p), (3*p, 8*p)])
            self.assertEqual(totals["held_or_disabled_bytes"], 2*p)

    def test_adjacency_keeps_slots_but_allows_one_managed_interval(self):
        for p in PAGES:
            slots = [(i*p, (i+1)*p) for i in range(64)]
            totals, runs = native.reference(native.case(p, slots, [(0, 64*p)], 64*p))
            self.assertEqual(runs, slots)
            self.assertEqual(totals["adopted_bytes"], 64*p)
            self.assertEqual(totals["refused_bytes"], 0)

    def test_disabled_is_distinct_from_refused(self):
        for page in PAGES:
            wire = [(0, M), (32*G, 33*G)]
            disabled, _ = native.reference(native.case(page, wire, enabled=False))
            refused, _ = native.reference(native.case(page, wire, eligible=M))
            self.assertEqual((disabled["ignored_bytes"], disabled["held_or_disabled_bytes"],
                              disabled["refused_bytes"]), (G, M, 0))
            self.assertEqual((refused["ignored_bytes"], refused["held_or_disabled_bytes"],
                              refused["refused_bytes"]), (G, 0, M))

    def test_aperture_span_is_not_candidate_capacity(self):
        for page, twig in ((4096, 2*M), (16384, 32*M)):
            rows = [(0, page), (twig, twig+page)]
            totals, _ = native.reference(native.case(page, rows, eligible=2*page))
            self.assertEqual(totals["eligible_bytes"], 2*page)
            self.assertEqual(totals["aperture_bytes"], 2*twig)
            self.assertIsNone(native.reference(native.case(page, rows, eligible=2*page, pa=twig+page)))

    def test_cap_is_only_applied_to_display(self):
        for p in PAGES:
            for cap, shown in ((None, 3*M), (0, 0), (2, 2*M), (native.U32, 3*M)):
                out, _ = native.reference(native.case(p, [(0, 8*M)], [(0, 3*M)], 8*M, limit=cap))
                self.assertEqual((out["eligible_bytes"], out["adopted_bytes"], out["refused_bytes"],
                                  out["reported_increment_bytes"]), (8*M, 3*M, 5*M, shown))

    def test_every_boot_variant_and_conservation(self):
        names = set()
        for name, values, expected in native.boot_cases():
            with self.subTest(name=name):
                names.add(name)
                out, slots = native.reference(values)
                self.assertEqual(out, expected)
                self.assertEqual(out["raw_bytes"], out["ignored_bytes"] +
                                 out["held_or_disabled_bytes"] + out["eligible_bytes"])
                self.assertEqual(out["eligible_bytes"], out["adopted_bytes"]+out["refused_bytes"])
                self.assertEqual(out["eligible_bytes"], sum(b-a for a, b in slots))
                self.assertTrue(all(b <= values[1] for a, b in slots))
                self.assertLessEqual(out["reported_increment_bytes"], out["adopted_bytes"])
        self.assertTrue(names)
        self.assertEqual(names, {name for name, _ in demos.variants()})

    def test_native_harness_detects_dirty_failure(self):
        # A simulated failing function leaves its prefilled result untouched.
        def untouched(*_):
            return 1
        with self.assertRaisesRegex(ValueError, "reset mismatch"):
            native.exercise_one(untouched, "dirty", native.case(8192), False)
