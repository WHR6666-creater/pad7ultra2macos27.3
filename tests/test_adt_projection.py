"""Bounded synthetic-only ADT normalization tests. No source checkout or native code needed."""
from contextlib import redirect_stderr
import io
import struct
import unittest

from tools import adt_projection as ap

entry = ap.entry
pack64 = lambda x: struct.pack("<Q", x)


def node(name, props=(), children=()):
    return entry([(b"name", name+b"\0"), *props], children)


def root(children, extras=()):
    return node(b"device-tree", extras, children)


class AppleProjection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.packet = ap.samples.bundle()
        cls.view = cls.packet[4][ap.bs.NAMES[1]]
        cls.values = ap.field_bytes(cls.view)
        cls.fields = tuple(zip(ap.TARGETS, cls.values))
        cls.chosen = node(b"chosen", cls.fields)

    def rejected(self, data, reason=None):
        with self.assertRaises(ValueError) as problem:
            ap.project(data, tree_length=len(data))
        if reason:
            self.assertEqual(str(problem.exception), reason)
        self.assertRegex(str(problem.exception), r"^E_[A-Z_]+$")

    def projected(self, data):
        return ap.project(data, tree_length=len(data))

    def changed(self, index, value):
        fields = list(self.fields)
        fields[index] = (fields[index][0], value)
        return root([node(b"chosen", fields)])

    def test_all_orderings_and_original_bound_sessions(self):
        seen = set()
        def check(tree, values):
            self.assertEqual(len(values), 6)
            self.assertEqual(ap.field_bytes(self.projected(tree)), values)
            seen.add(len(tree))
        report = ap.exercise(check)
        self.assertEqual(report["field_orders"], 720)
        self.assertEqual(set(report["cases"]), {name for name, _ in ap.samples.variants()})
        self.assertEqual(report["bound_replays"], 3*len(report["cases"]))
        self.assertEqual(report["valid_comparisons"], report["field_orders"]+report["bound_replays"])
        self.assertGreaterEqual(len(seen), 2)
        self.assertFalse(report["bootable"])
        self.assertFalse(report["device_verified"])
        self.assertEqual((report["full_trees_saved"], report["unrelated_values_exported"]), (0, 0))
        self.assertIsNone(report["actual_device_bytes"])
        report["short_inputs"] = ap.truncations()
        reread = ap.records.parse_json(ap.records.encode(report).encode("utf8"))
        self.assertEqual(ap.render(report), ap.render(reread))

    def test_nonselected_data_never_enters_projection(self):
        sample = b"opaque-unrelated-sample"
        subtree = node(b"arm-io", [(b"hidden", sample)], [node(b"child", [(b"empty", b"")])])
        chosen = entry([(b"irrelevant", sample), *self.fields, (b"name", b"chosen\0")], [subtree])
        data = root([subtree, chosen, node(b"after")], [(b"empty-flag", b""), (b"extra", sample)])
        view = self.projected(data)
        self.assertEqual(view, self.view)
        self.assertNotIn(sample, view)
        self.assertEqual(self.projected(view), view)

    def test_zero_and_odd_payloads_and_maximum_names(self):
        extras = [(b"k"*31, b""), (b"tiny", b"x"), (b"two", b"xy"), (b"three", b"abc")]
        data = root([node(b"n"*63, extras), self.chosen])
        self.assertEqual(self.projected(data), self.view)
        self.rejected(root([node(b"n"*64), self.chosen]), "E_ADT_NODE_NAME")
        self.rejected(root([self.chosen], [(b"k"*32, b"")]), "E_ADT_KEY")

    def test_tree_length_is_exact_and_bounded(self):
        original = ap.expanded(self.view, length=ap.MAX_TREE)
        self.assertEqual(self.projected(original), self.view)
        self.rejected(original+bytes(4), "E_ADT_LENGTH")
        self.rejected(self.view+b"x", "E_ADT_LENGTH")
        self.rejected(self.view+bytes(4), "E_ADT_TRAILING")
        for n in (len(self.view)+4, len(self.view)-4, True, float(len(self.view)), 0):
            with self.assertRaisesRegex(ValueError, "E_ADT_LENGTH"):
                ap.project(self.view, tree_length=n)
        self.rejected(bytearray(self.view), "E_ADT_LENGTH")

    def test_all_prefixes_rejected(self):
        self.assertEqual(ap.truncations(), len(ap.expanded(self.view, 1)))

    def test_depth_64_is_inclusive_without_recursive_parser(self):
        extra = node(b"deep")
        for _ in range(63):
            extra = node(b"deep", children=[extra])
        self.assertEqual(self.projected(root([self.chosen, extra])), self.view)
        self.rejected(root([self.chosen, node(b"deep", children=[extra])]), "E_ADT_CHILDREN")

    def test_limit_on_nodes_and_properties(self):
        children = [node(str(i).encode()) for i in range(ap.MAX_NODES-2)]
        self.assertEqual(self.projected(root([self.chosen, *children])), self.view)
        self.rejected(root([self.chosen, *children, node(b"extra")]), "E_ADT_CHILDREN")
        props = [(f"p{i}".encode(), b"") for i in range(ap.PER_NODE-1)]
        self.assertEqual(self.projected(root([self.chosen], props)), self.view)
        self.rejected(root([self.chosen], [*props, (b"last", b"")]), "E_ADT_PROPERTIES")
        budget = [node(f"n{i}".encode(), props) for i in range(ap.MAX_PROPERTIES//ap.PER_NODE)]
        self.rejected(root([self.chosen, *budget]), "E_ADT_PROPERTIES")

    def test_unsupported_property_flags_even_on_unrelated_keys(self):
        for key in (*ap.TARGETS, b"opaque"):
            with self.subTest(key=key):
                tree = ap.expanded(self.view)
                i = tree.index(key.ljust(32, b"\0"))+32
                size = struct.unpack_from("<I", tree, i)[0]
                self.rejected(tree[:i]+struct.pack("<I", size | (1 << 31))+tree[i+4:], "E_ADT_FLAGS")
                self.rejected(tree[:i]+struct.pack("<I", 1 << 30)+tree[i+4:], "E_ADT_VALUE_LENGTH")

    def test_misaligned_missing_or_nonzero_padding(self):
        sample = root([self.chosen], [(b"foo", b"abc")])
        i = sample.index(b"abc\0")+3
        self.rejected(sample[:i]+b"\1"+sample[i+1:], "E_ADT_PADDING")
        self.rejected(sample[:i]+sample[i+1:]+b"\0")
        self.rejected(sample[:i]+bytes(1)+sample[i:-1])

    def test_incorrect_declared_counts_and_missing_name(self):
        for header in ((0, 1), (2**32-1, 1), (1, 2**32-1), (1, 2), (1, 0)):
            self.rejected(ap.NODE.pack(*header)+self.view[8:])
        self.rejected(root([entry(self.fields)]))
        self.rejected(root([entry([(b"opaque", b"sample")]), self.chosen]))

    def test_chosen_path_cannot_be_replaced_or_shadowed(self):
        self.rejected(root([node(b"parent", children=[self.chosen])]), "E_ADT_CHOSEN_ALIAS")
        self.rejected(root([self.chosen, self.chosen]), "E_ADT_DUPLICATE_PATH")
        self.rejected(root([node(b"q"), self.chosen, node(b"Q")]), "E_ADT_DUPLICATE_PATH")
        self.rejected(root([self.chosen, node(b"chosen@0")]), "E_ADT_CHOSEN_ALIAS")
        self.rejected(root([node(b"Chosen", self.fields)]), "E_ADT_CHOSEN_ALIAS")
        self.rejected(root([node(b"other")]), "E_ADT_MISSING_CHOSEN")
        self.rejected(node(b"top", children=[self.chosen]), "E_ADT_ROOT")
        for bad in (b"chosen/", b".", b"..", b" chosen", b"chosen\\foo", b"chosen\0extra", b"ch\xff"):
            self.rejected(root([self.chosen, node(bad)]), "E_ADT_NAME")

    def test_duplicate_unknown_and_selected_properties(self):
        for prop in (*self.fields, (b"name", b"chosen\0")):
            self.rejected(root([node(b"chosen", [*self.fields, prop])]), "E_ADT_DUPLICATE_PROPERTY")
        self.rejected(root([self.chosen], [(b"a", b"1"), (b"A", b"2")]), "E_ADT_DUPLICATE_PROPERTY")

    def test_all_six_fields_are_required_at_the_exact_path(self):
        for i, prop in enumerate(self.fields):
            with self.subTest(key=prop[0]):
                rest = [p for j, p in enumerate(self.fields) if i != j]
                self.rejected(root([node(b"chosen", rest)]), "E_ADT_CHOSEN_FIELDS")
                self.rejected(root([self.chosen], [prop]), "E_ADT_PROPERTY_PATH")
                self.rejected(root([self.chosen, node(b"other", [prop])]), "E_ADT_PROPERTY_PATH")
                self.rejected(root([node(b"chosen", self.fields, [node(b"child", [prop])])]),
                              "E_ADT_PROPERTY_PATH")

    def test_names_must_have_one_unambiguous_spelling(self):
        for key in (b"NAME", b"dram_base", b"DarwinBoot-memory-floor", b"darwinboot-memory-unknown"):
            self.rejected(root([self.chosen], [(key, b"abc")]), "E_ADT_KEY_ALIAS")
        self.rejected(root([self.chosen], [(b"k\0garbage", b"abc")]), "E_ADT_KEY")
        self.rejected(root([entry([(b"name", b"chosen"), *self.fields])]), "E_ADT_NODE_NAME")
        self.rejected(root([entry([(b"name", b"chosen\0\0"), *self.fields])]), "E_ADT_NAME")

    def test_aligned_outside_marker_only_at_selected_header(self):
        marker = ap.TARGETS[3].ljust(32, b"\0")
        self.rejected(root([self.chosen], [(b"opaque", marker+bytes(4))]), "E_ADT_OUTSIDE_AMBIGUOUS")
        other = node(b"after", [(b"x", marker+bytes(4))])
        self.rejected(root([self.chosen, other]), "E_ADT_OUTSIDE_AMBIGUOUS")
        # A non-record offset cannot be a hit for the loader's four-byte-stride name scan.
        data = root([self.chosen], [(b"opaque", b"x"+marker+bytes(4))])
        self.assertEqual(self.projected(data), self.view)

    def test_field_and_slot_lengths(self):
        for i in (0, 1, 4, 5):
            for n in (0, 4, 7, 9, 16):
                self.rejected(self.changed(i, bytes(n)), "E_ADT_SCALAR")
        for i in (2, 3):
            for n in (0, 8, 15, 17, 16*65):
                self.rejected(self.changed(i, bytes(n)), "E_ADT_SLOTS")
            for n in (16, 16*64):
                self.assertEqual(ap.field_bytes(self.projected(self.changed(i, bytes(n))))[i], bytes(n))

    def test_scalar_geometry_rejects_bad_alignment_and_overflow(self):
        self.rejected(self.changed(0, pack64(123)), "E_ADT_CONFIG")
        for i, value in ((1, 5), (1, 12*ap.bv.G), (4, 1), (5, 0), (5, 1),
                         (4, (1 << 64)-4096)):
            self.rejected(self.changed(i, pack64(value)), "E_ADT_DRAM")

    def test_table_rows_alignment_order_and_overlap(self):
        pair = lambda a, n: struct.pack("<QQ", a, n)
        for data in (pair(1, 4096), pair(0, 1), pair(4096, 0), bytes(16)+pair(0, 4096),
                     pair(4096, 8192)+pair(8192, 4096), pair((1 << 64)-4096, 8192)):
            self.rejected(self.changed(2, data))
        self.rejected(self.changed(3, pair(0, 4096)), "E_OUTSIDE_SIZE")
        self.rejected(self.changed(3, pair(4096, ap.bv.M)), "E_OUTSIDE_SIZE")
        self.rejected(self.changed(2, self.values[3]), "E_ADT_TABLE_CONFLICT")

    def test_structural_success_does_not_replace_independent_digest(self):
        view = self.projected(self.changed(1, pack64(0)))
        self.assertNotEqual(view, self.view)
        raw, blobs, anchor, side, files, expected = self.packet
        altered = {**files, ap.bs.NAMES[1]: view}
        report = ap.bs.evaluate(raw, blobs, anchor, side, altered, expected, kind="synthetic")
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["reasons"], ["E_BOOT_DIGEST"])

    def test_no_file_or_capture_mode(self):
        for argv in (["--capture", "sample"], ["--demo", "--input", "sample"]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
                ap.main(argv)
            self.assertEqual(stopped.exception.code, 2)
