"""Structural prelink tests. Only invented bundle IDs and unexecuted data."""
import copy
import struct
import unittest
from collections import Counter
from types import SimpleNamespace

from tools.bringup import prelink as p, sources


def row(name, *libs):
    return {"CFBundleIdentifier": name, "OSBundleLibraries": {k: "1.0" for k in libs}}


def database():
    return p.inventory([row("root.a", "a.lib", "b.lib"), row("a.lib", "common"),
                        row("b.lib", "common", "extra"), row("common"), row("extra")])


def table(rows):
    strings = bytearray(b"\0")
    data = bytearray(24)
    for name, kind, value in rows:
        data += struct.pack("<IBBHQ", len(strings), kind, 1, 0, value)
        strings += name.encode("ascii") + b"\0"
    struct.pack_into("<4I", data, 8, 24, len(rows), len(data), len(strings))
    return SimpleNamespace(data=data+strings, command=lambda _: (0, 24))


class ClosureTests(unittest.TestCase):
    def test_pins_and_version(self):
        refs = sources.pins()
        self.assertTrue(refs["core"]["files"][sources.PROFILE])
        self.assertEqual(refs["mu"]["commit"][:8], "286b21be")

    def test_shared_dependency_survives_trim(self):
        root, excluded, all_ids, reduced = p.sets(database(), ["root.a", "!b.lib"])
        self.assertEqual(root, {"root.a"})
        self.assertEqual(excluded, {"b.lib"})
        self.assertEqual(all_ids-reduced, {"b.lib", "extra"})
        self.assertIn("common", reduced)

    def test_no_reduction_as_default(self):
        _, _, full, selected = p.sets(database(), ["root.a"])
        self.assertEqual(full, selected)
        self.assertEqual(len(full), 5)

    def test_cycle_terminates(self):
        graph = p.inventory([row("aa", "bb"), row("bb", "aa")])
        self.assertEqual(p.dependencies(graph, ["bb"]), {"aa", "bb"})

    def test_conflicting_or_omitted_roots(self):
        for roots in (["root.a", "!root.a"], ["!root.a"], ["root.a", "root.a"],
                      ["root.a", "!unknown"], [], ["!"], ["not_a_root"]):
            with self.subTest(roots=roots), self.assertRaises(ValueError):
                p.sets(database(), roots)

    def test_dangling(self):
        with self.assertRaises(ValueError):
            p.sets(p.inventory([row("root.a", "other")]), ["root.a"])

    def test_ambiguous_or_malformed(self):
        for rows in ([row("a"), row("a")], [row("")], [dict(row("a"), OSBundleLibraries=[])]):
            with self.assertRaises(ValueError):
                p.inventory(rows)


class PairTests(unittest.TestCase):
    def test_no_interior_guess(self):
        self.assertEqual(p.classes([], {"fn": 9}, {}, True, bool), "unnamed")
        self.assertEqual(p.classes(["unknown"], {"fn": 9}, {}, True, bool), "absent")

    def test_aliases(self):
        self.assertEqual(p.classes(["a", "b"], {"a": 7, "b": 7}, {"a": 7}, True, bool), "code")
        self.assertEqual(p.classes(["a", "b"], {"a": 7, "b": 8}, {"a": 7}, True, bool), "conflict")

    def test_export_and_kind(self):
        self.assertEqual(p.classes(["a"], {"a": 7}, {}, True, bool), "local_only")
        self.assertEqual(p.classes(["a"], {"a": 7}, {"a": 7}, False, bool), "different_kind")
        self.assertEqual(p.classes(["a"], {"a": 7}, {"a": 7}, False, lambda a: False), "data")

    def test_public_symbols_exclude_private_externals(self):
        image = table([("fn", 15, 4), ("fn", 14, 9), ("priv", 31, 11), ("loc", 14, 12),
                       ("undef", 1, 0), ("debug", 239, 7)])
        names, external = p.native_symbols(image)
        self.assertEqual(names, {"fn": 4, "priv": 11, "loc": 12})
        self.assertEqual(external, {"fn": 4})

    def test_ambiguous_definition(self):
        self.assertEqual(p.native_symbols(table([("fn", 15, 1), ("fn", 15, 2)])), ({}, {}))

    def test_symbol_table_bounds(self):
        for index, n in ((8, 200), (12, 1000), (16, 900), (20, 0), (24, 8888)):
            image = table([("fn", 15, 999)])
            struct.pack_into("<I", image.data, index, n)
            with self.subTest(i=index), self.assertRaises(ValueError):
                p.native_symbols(image)

    def test_unterminated_symbol(self):
        image = table([("fn", 15, 999)])
        image.data[-1] = 70
        with self.assertRaises(ValueError):
            p.native_symbols(image)

    def test_site_and_target_counts(self):
        rows = [("data", Counter(a=2, b=8), False), ("unnamed", Counter(b=1, c=2), True),
                ("code", Counter(a=1), True), ("local_only", Counter(a=1), True)]
        out = p.summarize(rows, {"a", "b", "empty"}, {"a", "b"})
        p.verify_totals(out)
        self.assertEqual((out["reference_sites"], out["unique_targets"]), (13, 4))
        self.assertEqual((out["unresolved"], out["strict_blockers"]), (1, 2))
        self.assertEqual((out["with_image"], out["consumers"], out["bundles"]), (2, 2, 3))

    def test_tampered_totals(self):
        data = p.summarize([("absent", Counter(a=2), False)], {"a"}, {"a"})
        for key in ("unique_targets", "unresolved", "strict_blockers", "absent", "consumers", "code"):
            altered = copy.deepcopy(data)
            altered[key] += 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                p.verify_totals(altered)

    def test_owner_ranges(self):
        def reader(_, start):
            return SimpleNamespace(mapped=lambda: [(start, start+4)])
        lookup = p.regions(reader, b"", {"x": (0, 4), "y": (0, 8)})
        self.assertEqual([lookup(x) for x in (3, 4, 7, 8, 12)], [None, "x", "x", "y", None])
        with self.assertRaises(ValueError):
            p.regions(reader, b"", {"x": (0, 0), "y": (0, 3)})
