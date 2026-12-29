"""Compare invented extension graphs and reject inconsistent public counts."""
from __future__ import annotations

from collections import Counter
import random
import unittest

from tools.bringup import edges, evidence
from tools.bringup.prelink import KERNEL


def by_image(address):
    return {0: KERNEL, 1: "first", 2: "second", 3: "third"}.get(address // 128)


class ObservedReferences(unittest.TestCase):
    def test_pair_multiplicity(self):
        uses = {128: (260,), 136: (260,), 144: (3,), 264: (147,), 272: (276,), 0: (42,)}
        found = edges.census(uses, by_image, {"first", "second"})
        self.assertEqual(found, {("first", "second"): 2, ("first", KERNEL): 1,
                                 ("second", "first"): 1, ("second", "second"): 1,
                                 (KERNEL, KERNEL): 1})

    def test_unknown_or_split_reference(self):
        for at, target in [(640, 128), (128, 640), (124, 144), (250, 259), (257, 384)]:
            with self.subTest(site=at, target=target), self.assertRaises(ValueError):
                edges.census({at: (target,)}, by_image, {"first", "second"})

    def test_malformed_site(self):
        for at in [-4, 1 << 64, (1 << 64) - 7, False, "128", 1.25]:
            with self.subTest(site=at), self.assertRaises(ValueError):
                edges.census({at: (1,)}, by_image, {"first"})

    def test_malformed_target(self):
        for bad in [(), [], {}, None, "bad", (1 << 64,), (-1,), (False,), (128.25,)]:
            with self.subTest(target=bad), self.assertRaises(ValueError):
                edges.census({140: bad}, by_image, {"first"})

    def test_no_empty_inventory(self):
        for entries in [set(), {KERNEL}, {"first", None}, {"first"}]:
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                edges.census({}, by_image, entries)

    def test_do_not_traverse_back_from_the_old_kernel(self):
        pairs = {("a", KERNEL): 9, (KERNEL, "b"): 4, ("a", "a"): 5, ("b", "a"): 5}
        self.assertEqual(edges.reach(pairs, {"a"}), ({"a"}, []))
        self.assertEqual(edges.reach(pairs, {"b"}), ({"a", "b"}, [1]))

    def test_multiple_consumers_one_provider(self):
        graph = {"a": {"b", "c"}, "d": {"b"}, "b": set(), "c": set()}
        pairs = {("a", "b"): 5, ("d", "b"): 3, ("a", KERNEL): 6, ("d", "d"): 10}
        got = edges.coverage(pairs, graph, {"a", "d"})
        self.assertEqual((got["outside_sites"], got["outside_pairs"], got["outside_providers"]),
                         (8, 2, 1))
        self.assertEqual(got["declared_outside_observed"], 2)
        self.assertEqual(got["declared_outside_unobserved"], 1)
        self.assertEqual((got["kernel_sites"], got["self_sites"]), (6, 10))

    def test_equal_size_different_members(self):
        graph = {"a": {"b"}, "b": set(), "c": set()}
        links = {("a", "c"): 5}
        report = edges.compare(links, graph, {"a"}, {"a", "b"})
        self.assertFalse(report["same_members_as_declared"])
        self.assertEqual(report["beyond_declared"], 1)
        self.assertEqual(report["declared_not_reached"], 1)
        group = report["groups"]["upstream_profile"]
        self.assertEqual(group["outside_without_direct_declaration"], 1)
        self.assertEqual(group["declared_outside_unobserved"], 1)
        self.assertEqual(group["sites_without_direct_declaration"], 5)

    def test_chained_diamond_with_cycle(self):
        graph = {"r": {"b", "c"}, "b": {"d"}, "c": {"d"}, "d": {"r"}, "e": set()}
        pairs = {(a, b): 1 for a, members in graph.items() for b in members}
        got = edges.compare(pairs, graph, {"r"}, {"r", "b", "c", "d"})
        self.assertTrue(got["same_members_as_declared"])
        self.assertEqual(got["groups"]["upstream_profile"]["additional_per_wave"], [2, 1])
        self.assertEqual(got["groups"]["declared"]["additional_per_wave"], [])

    def test_invalid_edge_counts(self):
        for n in [0, -1, True, 1.5, "3"]:
            with self.subTest(n=n), self.assertRaises(ValueError):
                edges.reach({("a", "b"): n}, {"a"})

    def test_orphan_image_or_declaration(self):
        for bad in [{"a": {"missing"}}, {"a": set()}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                edges.coverage({("a", "b"): 1}, bad, {"a"})
        with self.assertRaises(ValueError):
            edges.coverage({("a", "b"): 1}, {"a": {"none"}, "b": set()}, {"a"})
        with self.assertRaises(ValueError):
            edges.compare({("a", "a"): 1}, {"a": set(), "b": set()}, {"a"}, {"b"})

    def test_reach_against_shortest_distances(self):
        rng = random.Random(26_062)
        for _ in range(160):
            size = rng.randrange(1, 13)
            ids = tuple(str(i) for i in range(size))
            links = {(a, b): rng.randrange(1, 8) for a in ids for b in ids if rng.random() < .22}
            initial = set(rng.sample(ids, rng.randrange(1, size + 1)))
            dist = {x: (0 if x in initial else size) for x in ids}
            for _ in ids:
                for a, b in links:
                    dist[b] = min(dist[b], dist[a]+1)
            levels = Counter(k for k in dist.values() if 0 < k < size)
            answer = ({x for x in ids if dist[x] < size}, [levels[i] for i in sorted(levels)])
            self.assertEqual(edges.reach(links, initial), answer)


class PublicCounts(unittest.TestCase):
    def check_invalid(self, data):
        with self.assertRaises((ValueError, KeyError)):
            evidence.verify_dependencies(evidence.read("prelink"), evidence.read("extended-prelink"), data)

    def test_missing_reference_audit(self):
        report = evidence.read("bundles")
        del report["references"]
        self.check_invalid(report)

    def test_mutated_scope_counts(self):
        report = evidence.read("bundles")
        for scope, row in report["references"]["groups"].items():
            for field, value in row.items():
                other = evidence.read("bundles")
                altered = other["references"]["groups"][scope]
                altered[field] = value + [0] if type(value) is list else value + 1
                with self.subTest(group=scope, key=field):
                    self.check_invalid(other)

    def test_unaccounted_root_or_false_closure(self):
        for key in ["recorded_sites", "from_original_kernel", "same_members_as_declared",
                    "beyond_declared", "declared_not_reached"]:
            data = evidence.read("bundles")
            refs = data["references"]
            refs[key] = False if key == "same_members_as_declared" else refs[key]+1
            with self.subTest(key=key):
                self.check_invalid(data)

    def test_boolean_is_not_a_count(self):
        data = evidence.read("bundles")
        data["references"]["groups"]["declared"]["outside_sites"] = False
        self.check_invalid(data)
