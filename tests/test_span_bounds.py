import random
import unittest

from tools import span_bounds as s


class SpanBounds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = s.context()
        cls.zero = s.vector(cls.ctx, s.ALIGN, 0)

    def run_case(self, offset, page=s.ALIGN, slots=64):
        return s.one(self.ctx, s.vector(self.ctx, page, offset), slots)

    def test_reference_set(self):
        count = 0
        for values, ok in s.controls():
            if ok:
                s.bounds(values)
                count += 1
            else:
                with self.assertRaises(ValueError):
                    s.bounds(values)
        self.assertEqual((count, len(list(s.controls()))), (10, 44))

    def test_types_and_alignment(self):
        for i in range(len(self.zero)):
            for value in (False, "0", None, 0.5, -1, 2**64):
                with self.assertRaisesRegex(ValueError, "E_INTEGER"):
                    s.bounds(self.zero[:i] + (value,) + self.zero[i + 1 :])
        for n in (0, 1, False, 4096.0, -4096, 32768):
            with self.assertRaisesRegex(ValueError, "E_OFFSET"):
                s.vector(self.ctx, n, 0)
        for offset in (-4096, True, 0.0, 1, s.BLOCK, 2**64):
            with self.assertRaisesRegex(ValueError, "E_OFFSET"):
                s.vector(self.ctx, 4096, offset)
        for offset in (4096, 8192, 12288):
            with self.assertRaisesRegex(ValueError, "E_RUN"):
                s.bounds(s.vector(self.ctx, 4096, offset))

    def test_head_matches_real_span(self):
        self.assertEqual(s.bounds(self.zero), (8000 * s.M, 0, 253 * s.M, 0))
        self.assertEqual(
            s.bounds((s.ALIGN, 0, 12 * s.G, 4 * s.G, 8 * s.G, 4 * s.G, 8 * s.G, 128 * s.M)),
            (8 * s.G, 0, 256 * s.M, 0),
        )
        with self.assertRaisesRegex(ValueError, "E_LAYOUT"):
            s.bounds(self.zero[:4] + (253 * s.M - 4096,) + self.zero[5:])

    def test_static_ceiling_not_equivalent_to_post_allocation(self):
        for page, expected in ((4096, 9994428416), (16384, 9994420224)):
            base = self.run_case(0, page)
            self.assertEqual(base["before"], expected)
            self.assertEqual(base["after"], expected - 253 * s.M)
            self.assertFalse(base["aperture_rejected"])
            self.assertEqual(base["trimmed"], 0)

    def test_offset_twig_and_slot_loss(self):
        a = self.run_case(2 * s.M, 4096)
        self.assertEqual(a["carried_prefix"], 2 * s.M)
        self.assertEqual(a["before"], self.run_case(0, 4096)["before"])
        self.assertEqual(self.run_case(2 * s.M, 4096, 4)["before"], a["before"] - 2 * s.M)
        b = self.run_case(2 * s.M)
        self.assertEqual(b["carried_prefix"], 0)
        self.assertTrue(b["aperture_rejected"])
        self.assertEqual(b["held"], 2 * s.M)
        self.assertEqual(self.run_case(2 * s.M, 16384, 4)["held"], 0)
        self.assertEqual(self.run_case(2 * s.M, 16384, 4)["before"], b["before"])

    def test_tiny_prefix_is_filtered(self):
        for n in (s.ALIGN, s.M - s.ALIGN):
            row = self.run_case(n)
            self.assertEqual((row["held"], row["trimmed"]), (0, 2 * s.M))
            self.assertFalse(row["aperture_rejected"])
        self.assertTrue(self.run_case(s.M)["aperture_rejected"])

    def test_asymmetric_end(self):
        row = self.run_case(s.BLOCK - s.ALIGN)
        self.assertEqual(row["before"], 9994420224 - 32 * s.M + s.ALIGN)
        self.assertEqual(row["trimmed"], 32 * s.M)
        self.assertLess(row["after"], row["before"])
        self.assertLessEqual(row["held"], 32 * s.M)
        self.assertEqual(self.run_case(s.BLOCK - s.ALIGN, 4096)["carried_prefix"], 30 * s.M)

    def test_largest_valid_window_by_enumeration(self):
        rand = random.Random(8051262)
        for _ in range(120):
            page = rand.choice((4096, 16384))
            cap = rand.randrange(128, 8193) * s.STEP
            available = rand.randrange(16384, 1048577) * s.ALIGN
            base = rand.randrange(1, 8192) * s.ALIGN
            size = base + available
            data = (page, 0, size, base, available, base, cap, 64 * s.M)
            solution = s.bounds(data)
            multiple = cap
            while base + multiple > size:
                multiple -= s.STEP
            self.assertEqual(solution[0], multiple)
            self.assertEqual(solution[0] + solution[1], cap)
            lower = base - solution[3]
            self.assertEqual(lower % (2 * s.M if page == 4096 else 32 * s.M), 0)
            self.assertLessEqual(lower, base)

    def test_invalid_inputs_cannot_expand(self):
        with self.assertRaisesRegex(ValueError, "E_DRAM"):
            s.bounds((s.ALIGN, s.TOP - s.ALIGN + 1, 2 * s.G, 0, s.G, s.ALIGN, s.G, 64 * s.M))
        with self.assertRaisesRegex(ValueError, "E_RUN"):
            s.bounds((s.ALIGN, 0, 12 * s.G, 32 * s.G, s.G, 32 * s.G, s.G, 64 * s.M))
        with self.assertRaisesRegex(ValueError, "E_SIZE"):
            s.bounds(
                (s.ALIGN, 0, 12 * s.G, 4 * s.G, 8 * s.G, 12 * s.G - 128 * s.M, 8 * s.G, 64 * s.M)
            )
        for invalid in (0, 1, 5, 65, 4.0):
            with self.assertRaisesRegex(ValueError, "E_SLOTS"):
                self.run_case(0, 4096, invalid)

    def test_no_hardware_or_capacity_claim(self):
        for field in (
            "actual_offset_bytes",
            "actual_window_bytes",
            "xnu_owned_bytes",
            "runtime_free_bytes",
        ):
            self.assertIsNone(s.SAFE[field])
        for field in (
            "bootable",
            "device_verified",
            "device_modified",
            "source_maps_modified",
            "maps_emitted",
        ):
            self.assertIs(s.SAFE[field], False)
        self.assertEqual(s.SAFE["bank2_counted_bytes"], 0)
        self.assertEqual(s.SAFE["authorized_increment_bytes"], 0)
