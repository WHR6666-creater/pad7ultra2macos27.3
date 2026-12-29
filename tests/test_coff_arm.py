"""The COFF parser runs on made-up object bytes, without compilers or the reference cache."""

import struct
import unittest
from tools import coff_arm as coff
from tools import uefi_compare as cmp
from tools import uefi_objects as u


def tiny():
    # An inert four-byte .text sample, one external function and no executable header.
    head = struct.pack("<HHIIIHH", 0xAA64, 1, 31, 64, 1, 0, 0)
    sec = struct.pack("<8s6IHHI", b".text", 0, 0, 4, 60, 0, 0, 0, 0, 0x60000020)
    sym = struct.pack("<8sIhHBB", b"probe", 0, 1, 0x20, 2, 0)
    return head + sec + bytes(4) + sym + struct.pack("<I", 4)


def change(b, offset, fmt, value):
    t = bytearray(b)
    struct.pack_into("<" + fmt, t, offset, value)
    return bytes(t)


def video():
    pack = struct.pack
    strings = b"jh_uefi_video\0jh_uefi_abi\0jh_uefi_table_probe\0"
    head = pack("<HHIIIHH", 0xAA64, 2, 105, 216, 4, 0, 0)
    text = pack("<8s6IHHI", b".text", 0, 0, 4, 100, 0, 0, 0, 0, 0x60000020)
    data = pack("<8s6IHHI", b".rdata", 0, 0, 112, 104, 0, 0, 0, 0, 0x40000040)
    symbols = pack("<IIIhHBB", 0, 4, 0, 1, 0x20, 2, 0) + pack("<IIIhHBB", 0, 18, 0, 2, 0, 2, 0)
    symbols += pack("<8sIhHBB", b"ZeroMem", 0, 0, 0, 2, 0)
    symbols += pack("<IIIhHBB", 0, 30, 0, 1, 0x20, 2, 0)
    return (
        head
        + text
        + data
        + bytes(4)
        + pack("<28I", *u.ABI)
        + symbols
        + pack("<I", len(strings) + 4)
        + strings
    )


class ObjectTests(unittest.TestCase):
    def reject(self, b):
        with self.assertRaises(ValueError):
            coff.parse(b)

    def test_empty_and_truncations(self):
        for b in (tiny(), video()):
            for end in range(len(b)):
                self.reject(b[:end])

    def test_symbol_record(self):
        x = coff.parse(tiny())
        self.assertEqual(x["functions"], ["probe"])
        self.assertEqual(x["imports"], [])
        self.assertEqual(x["text_bytes"], 4)

    def test_no_images(self):
        for bad in (b"MZ", b"!<arch>\n", b"\x00\x00\xff\xff", b"\xcf\xfa\xed\xfe"):
            self.reject(bad + tiny())
        for m in (0x14C, 0x8664, 0xA641, 0xA64E, 0):
            self.reject(change(tiny(), 0, "H", m))
        self.reject(change(tiny(), 16, "H", 240))
        self.reject(change(tiny(), 18, "H", 2))

    def test_coff_timestamp_only(self):
        base = coff.parse(tiny())
        new = coff.parse(change(tiny(), 4, "I", 0x1234))
        self.assertEqual(base["sha256_without_timestamp"], new["sha256_without_timestamp"])
        self.assertNotEqual(base["sha256"], new["sha256"])
        edit = coff.parse(change(tiny(), 60, "I", 1))
        self.assertNotEqual(base["sha256_without_timestamp"], edit["sha256_without_timestamp"])

    def test_ranges(self):
        for pos in (8, 12, 36, 40, 44, 48, 78, 82):
            self.reject(change(tiny(), pos, "I", 0xFFFFFFFF))
        self.reject(change(video(), 80, "I", 100))
        self.reject(change(tiny(), 40, "I", 59))
        self.reject(change(tiny(), 40, "I", 61))
        self.reject(tiny() + bytes(1))

    def test_untrusted_section(self):
        for name in (b".drectve", b".idata", b".evil", b".rdata", b"/2", b"/-3"):
            self.reject(change(tiny(), 20, "8s", name))
        self.reject(change(tiny(), 56, "I", 0xE0000020))

    def test_symbol_link_and_class(self):
        for pos, fmt, value in [
            (76, "h", 2),
            (72, "I", 4),
            (78, "H", 0),
            (81, "B", 1),
            (80, "B", 3),
            (2, "H", 0),
            (52, "H", 1),
            (64, "8s", b"\0" * 8),
        ]:
            self.reject(change(tiny(), pos, fmt, value))

    def test_relocations(self):
        tree = bytearray(tiny())
        tree[64:64] = struct.pack("<IIH", 0, 0, 3)
        struct.pack_into("<I", tree, 8, 74)
        struct.pack_into("<I", tree, 44, 64)
        struct.pack_into("<H", tree, 52, 1)
        blob = bytes(tree)
        self.assertEqual(coff.parse(blob)["relocations"], 1)
        for pos, val in ((64, 1), (68, 1), (44, 60)):
            self.reject(change(blob, pos, "I", val))
        self.reject(change(blob, 72, "H", 0))

    def test_abi_values(self):
        sample = video()
        self.assertEqual(u.validate("video", sample)["abi"], u.ABI)
        for i, value in enumerate(u.ABI):
            with self.assertRaisesRegex(ValueError, "layout"):
                u.validate("video", change(sample, 104 + i * 4, "I", value ^ 1))

    def test_abi_names_and_contents(self):
        sample = video()
        for item in (
            change(sample, 220, "I", 3),
            change(sample, 220, "I", 1000),
            change(sample, 242, "I", 4),
            change(sample, 246, "h", 1),
            sample[:-1] + b"X",
        ):
            self.reject(item)
        with self.assertRaisesRegex(ValueError, "imports"):
            u.validate("video", change(sample, 252, "8s", b"Other"))
        with self.assertRaisesRegex(ValueError, "symbols"):
            u.validate("gop", sample)

    def test_header_constraints(self):
        self.assertEqual(len(u.FIELDS), 28)
        self.assertEqual(len(set(u.FIELDS)), len(u.ABI))
        self.assertEqual(set(u.SYMBOLS), set(u.LOCAL) | set(u.TAG))
        self.assertNotIn("host_buffers", u.SYMBOLS)
        self.assertNotIn("host_buffers", u.LOCAL)
        self.assertNotEqual(u.PINS[0], u.PINS[1])


class VideoTests(unittest.TestCase):
    def test_minimal(self):
        self.assertEqual(cmp.expected([4, 4, 1, 1, 1, 1, 0], 3, 36), (1, [4, 1, 4, 1, 1, 32]))
        for mask in (0, 1, 2):
            self.assertEqual(cmp.expected([4, 4, 1, 1, 1, 1, 0], mask, 36), (3, [0] * 6))

    def test_border(self):
        self.assertEqual(cmp.expected([4, cmp.TOP - 4, 1, 1, 1, 1, 0], 3, 36)[0], 1)
        self.assertEqual(cmp.expected([4, cmp.TOP - 3, 1, 1, 1, 1, 0], 3, 36)[0], 3)
        self.assertEqual(cmp.expected([4, cmp.TOP - 4, 1, 1 << 31, 1 << 31, 1, 0], 3, 36)[0], 3)
        self.assertEqual(cmp.expected([4, 4, 1, 1, 1, 0, 0], 3, 36)[0], 2)

    def test_footprint(self):
        cases = list(cmp.modes())
        self.assertEqual(cases, list(cmp.modes()))
        counts = {1: 0, 2: 0, 3: 0}
        for fields, present, n in cases:
            status, row = cmp.expected(fields, present, n)
            counts[status] += 1
            if status == 1:
                self.assertEqual(fields[5], 1)
                self.assertLessEqual(row[2] * row[4], fields[1])
                self.assertGreaterEqual(row[2], row[3] * 4)
            else:
                self.assertEqual(row, [0] * 6)
        self.assertEqual(counts, {1: 1550, 2: 517, 3: 2079})
