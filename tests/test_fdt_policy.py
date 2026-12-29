import ctypes as c
import unittest

from tools import fdt_policy as policy

t = policy.t
h = policy.h


class CopyPolicy(unittest.TestCase):
    def test_provider_identity(self):
        s = "gBS->AllocatePages (AllocateAnyPages, EfiBootServicesData, EFI_SIZE_TO_PAGES (FdtSize), &CopyAddr);"
        self.assertEqual(policy.provider_type(s), "EfiBootServicesData")
        for wrong in (
            "",
            s + s,
            s.replace("BootServicesData", "ACPIReclaimMemory"),
            s.replace("CopyAddr", "Other"),
            s.replace("FdtSize", "Actual"),
        ):
            with self.assertRaisesRegex(ValueError, "E_PROVIDER_TYPE"):
                policy.provider_type(wrong)

    def test_limit_and_page_rounding(self):
        for length, size in ((4095, 4096), (4096, 4096), (4097, 8192), (h.LIMIT, h.LIMIT)):
            tree = policy.padded_tree(length)
            self.assertEqual(policy.checked_size(tree), size)
        with self.assertRaisesRegex(ValueError, "E_HOB_LENGTH"):
            policy.checked_size(policy.padded_tree(h.LIMIT + 1))

    def test_malformed_never_enters_c(self):
        tree = policy.padded_tree(4096)

        def fail(*args):
            self.fail("entered copy harness")

        for record in (
            None,
            tree[:39],
            tree[:-1],
            tree + b"\0",
            tree[:8] + b"\0" * 4 + tree[12:],
            tree.replace(b"linux,initrd-end", b"linux,absent-end"),
        ):
            with self.assertRaises(ValueError):
                policy.prepare(fail, record, 0)
        for mode in (True, False, 2, -1, None, 0.0):
            with self.assertRaisesRegex(ValueError, "E_MODE"):
                policy.prepare(fail, tree, mode)

    def test_harness_detects_corruption_and_type_lies(self):
        tree = policy.padded_tree(4097)

        def fn(alter):
            def copy(src, n, dst, cap, mode):
                c.memmove(dst, src, n)
                c.memset(c.byref(dst.contents, n), 0, cap - n)
                return alter(src, dst, cap)

            return copy

        def change(src, dst, cap):
            src[2] ^= 1
            return 9

        with self.assertRaisesRegex(ValueError, "E_SOURCE"):
            policy.prepare(fn(change), tree, 1)
        with self.assertRaisesRegex(ValueError, "E_SOURCE"):
            policy.prepare(fn(lambda *_: 4), tree, 1)
        for index in (-1, 0, len(tree), 8191, 8192):

            def flip(src, dst, cap):
                # Both guards are allocated by prepare, 16 bytes on each side.
                dst[index] ^= 1
                return 9

            with self.assertRaisesRegex(ValueError, "E_OUTPUT"):
                policy.prepare(fn(flip), tree, 1)

    def test_legacy_always_requires_hob(self):
        for typ in (4, 9):
            case, views = policy.maps_for(typ, 511, 1, 2, 48)
            with self.assertRaisesRegex(ValueError, "E_HOB_ENTRY"):
                h.review(case)
            if typ == 9:
                self.assertEqual(t.validate(case, views)["rounded_bytes"], 512)
            else:
                with self.assertRaisesRegex(ValueError, "E_DTB_LIFETIME"):
                    t.validate(case, views)

    def test_same_ram_identical_exclusions(self):
        for n in (1, 2, 5):
            pairs = [policy.maps_for(k, 513, 2, n, 64) for k in (4, 9)]
            compared = [policy.window_check(case, v, None) for case, v in pairs]
            self.assertEqual(compared[0], compared[1])
            self.assertEqual(len(compared[0]), 6)
            self.assertEqual(sum(b - a for a, b in compared[0][0][2]), 4 * policy.MIB)
            self.assertEqual(len(compared[0][1][1]), 2)
            case, v = pairs[1]
            lo = case["evidence"]["copy_start"]
            wrong = t.desc(7, lo - 2 * policy.MIB, 1024 + n, step=64)
            t.replace_map(v[2], wrong)
            with self.assertRaisesRegex(ValueError, "E_RESERVATION"):
                policy.window_check(case, v, None)
            with self.assertRaisesRegex(ValueError, "E_DTB_LIFETIME"):
                t.validate(case, v)

    def test_bound_inputs_only(self):
        for args in (
            (7, 511, 1, 1, 48),
            (4, 1, 1, 1, 48),
            (4, 511, False, 1, 48),
            (9, 513, 2, 0, 48),
            (9, 511, 2, 5, 1 << 32),
            (4, 511, 2, 5, 40.0),
        ):
            with self.assertRaises(ValueError):
                policy.maps_for(*args)

    def test_both_paths_and_drift(self):
        self.assertEqual(
            policy.matrix(),
            dict(
                pairs=72,
                provider_rejected=72,
                proposed_table_accepted=72,
                original_hob_rejected=144,
                single_stage_rejected=432,
                window_comparisons=864,
                promotions_to_ram=0,
                differences=0,
            ),
        )
        self.assertTrue(all(v is False or v is None or v == 0 for v in policy.SAFE.values()))
