"""Instruction subsets are pinned to the local compiler output. These are arithmetic test fixtures."""

from types import SimpleNamespace
import unittest
from tools import arm_integer as i, arm_program as p


def machine(words, args=()):
    image = SimpleNamespace(words=tuple(words), covered=set(), local={}, steps=0, calls=0)
    return i.IntegerRun(image, 0, args)


class Math(unittest.TestCase):
    def test_condition_pairs(self):
        for value in range(16):
            for code in range(0, 14, 2):
                self.assertNotEqual(i.condition(value, code), i.condition(value, code + 1))
            self.assertTrue(i.condition(value, 14))
            self.assertTrue(i.condition(value, 15))
            self.assertEqual(i.condition(value, 8), value & 6 == 2)
            self.assertEqual(
                i.condition(value, 12), not (value & 4) and bool(value & 8) == bool(value & 1)
            )

    def test_integer_flags(self):
        for width in (32, 64):
            midpoint = 1 << (width - 1)
            top = 2 * midpoint - 1
            self.assertEqual(i.nzcv(top, 1, width, False), (0, 6))
            self.assertEqual(i.nzcv(0, 1, width, True), (top, 8))
            self.assertEqual(i.nzcv(midpoint, 1, width, True), (midpoint - 1, 3))
            self.assertEqual(i.nzcv(midpoint - 1, 1, width, False), (midpoint, 9))
            self.assertEqual(i.nzcv(midpoint, midpoint, width, True), (0, 6))
            self.assertEqual(i.nzcv(midpoint, midpoint, width, False), (0, 7))

    def test_flags_order(self):
        for width in (32, 64):
            values = [0, 1, 4, (1 << (width - 1)) - 1, 1 << (width - 1), (1 << width) - 1]
            for a in values:
                for b in values:
                    _, f = i.nzcv(a, b, width, True)
                    aa = i.signed(a, width)
                    bb = i.signed(b, width)
                    self.assertEqual(i.condition(f, 0), a == b)
                    self.assertEqual(i.condition(f, 2), a >= b)
                    self.assertEqual(i.condition(f, 8), a > b)
                    self.assertEqual(i.condition(f, 10), aa >= bb)
                    self.assertEqual(i.condition(f, 12), aa > bb)

    def test_shifts(self):
        self.assertEqual(i.shift(0x80000000, 2, 31, 32), i.U32)
        self.assertEqual(i.shift(0x80000000, 1, 31, 32), 1)
        self.assertEqual(i.shift(1, 3, 1, 64), 1 << 63)
        self.assertEqual(i.shift(0x87654321, 3, 4, 32), 0x18765432)
        self.assertEqual(i.shift(0xFFFFFFFF, 0, 4, 32), 0xFFFFFFF0)
        with self.assertRaises(ValueError):
            i.shift(3, 0, 32, 32)

    def test_logical_immediates(self):
        for width in (32, 64):
            # N=0, imms=0 encodes a 32-bit element, duplicated for X registers.
            self.assertEqual(i.bitmask(0, width), 1 if width == 32 else 0x100000001)
            self.assertEqual(i.bitmask(0x3C << 10, width), int("55" * (width // 8), 16))
            self.assertEqual(i.bitmask(0x33 << 10, width), int("0f" * (width // 8), 16))
            with self.assertRaises(ValueError):
                i.bitmask(63 << 10, width)
        self.assertEqual(i.bitmask(1 << 22, 64), 1)
        self.assertEqual(i.bitmask((1 << 22) | (1 << 16), 64), 1 << 63)
        with self.assertRaises(ValueError):
            i.bitmask(1 << 22, 32)

    def test_upper_register(self):
        unit = machine([])
        unit.write(5, i.U64, 32)
        self.assertEqual(unit.read(5), i.U32)
        unit.write(31, 123)
        self.assertEqual(unit.read(31), 0)
        self.assertEqual(unit.read(31, sp=True), i.SP)
        for address in (i.SP - 1, i.SP + 16, i.SP - 8208):
            with self.assertRaises(ValueError):
                unit.write(31, address, sp=True)


class Bounds(unittest.TestCase):
    def test_stack_slot_nine(self):
        mem = i.Buffers([0] * 8 + [0xFEDCBA9876543210])
        self.assertEqual(mem.get(i.SP, 8), 0xFEDCBA9876543210)
        with self.assertRaises(ValueError):
            mem.put(i.SP, 8, 0)
        with self.assertRaises(ValueError):
            mem.get(i.SP - 1, 1)
        mem.put(i.SP - 8, 4, 7)
        self.assertEqual(mem.get(i.SP - 8, 4), 7)
        with self.assertRaises(ValueError):
            mem.get(i.SP - 8, 8)

    def test_memory(self):
        out = bytearray([13] * 4)
        mem = i.Buffers([b"abc", out])
        a, b = mem.inputs
        self.assertEqual(mem.get(a, 2), 0x6261)
        self.assertEqual(mem.get(a + 2, 1), 99)
        with self.assertRaises(ValueError):
            mem.put(a, 1, 0)
        for address in (0, -1, a - 1, b + 4, i.U64):
            with self.assertRaises(ValueError):
                mem.get(address, 1)
        with self.assertRaises(ValueError):
            mem.get(a, 4)
        mem.put(b + 1, 2, 0x2345)
        self.assertEqual(list(out), [13] * 4)
        mem.commit()
        self.assertEqual(list(out), [13, 69, 35, 13])

    def test_invalid_parameters(self):
        data = bytearray(1)
        for args in ([0] * 10, [-1], [None], [False], [2**64], [data, data], [bytes(262145)]):
            with self.assertRaises(ValueError):
                i.Buffers(args)

    def test_return_without_corruption(self):
        obj = machine([0xD65F03C0], [5])
        self.assertEqual(obj.run(), 5)
        self.assertEqual(obj.image.covered, {0})
        self.assertEqual(obj.image.calls, 1)
        self.assertEqual(obj.image.steps, 1)

    def test_unsupported_never_continues(self):
        for word in (0, 0xFFFFFFFF, 0xD503201F, 0xD503237F, 0xD65F0FFF):
            x = machine([word, 0xD65F03C0])
            with self.assertRaises(ValueError):
                x.run()
            self.assertNotIn(4, x.image.covered)
            self.assertEqual(x.image.calls, 0)

    def test_register_preservation(self):
        for idx in (18, 19, 29, 30):
            x = machine([0xD65F03C0])
            x.x[idx] = 0
            with self.assertRaises(ValueError):
                x.run()

    def test_step_limit(self):
        x = machine([0xD65F03C0])
        x.steps = 120000
        with self.assertRaisesRegex(ValueError, "steps"):
            x.run()

    def test_bounds(self):
        for value in (-1, -4, 2, 4):
            x = machine([0xD65F03C0])
            x.pc = value
            with self.assertRaisesRegex(ValueError, "pc"):
                x.run()

    def test_reject_out_of_scope(self):
        for flavor in ("arm64e", "arm64e-profile"):
            for key in ("Ufs", "Dynamic", "Boot", "unknown"):
                with self.assertRaisesRegex(ValueError, "scope"):
                    p.Program(flavor, key, {})
        with self.assertRaisesRegex(ValueError, "scope"):
            p.Program("x64", "Gop", {})

    def test_no_imported_assembly(self):
        self.assertEqual(set(p.LOCAL), {"Ufs", "Pps", "Dynamic"})
        self.assertEqual(sum(len(names) for names in p.LABELS.values()), 14)
        self.assertEqual(sum(len(names) for k, names in p.LABELS.items() if k not in p.LIMITED), 10)
