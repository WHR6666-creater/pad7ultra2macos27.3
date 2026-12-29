import copy
import unittest
from tools import table_route as r
from tools import table_route_native as n


class TableRoute(unittest.TestCase):
    def test_both_consumers_are_separate(self):
        case, views = r.example()
        self.assertEqual(r.validate(case, views)["source_bytes"], 513)
        with self.assertRaisesRegex(ValueError, "E_HOB_ENTRY"):
            r.h.review(case)
        hob = r.h.minimal()
        self.assertEqual(r.h.review(hob)["source_bytes"], 513)
        with self.assertRaisesRegex(ValueError, "E_TABLE_CONFLICT"):
            r.validate(hob, views)

    def test_current_type_not_accepted(self):
        for k in range(17):
            if k == 9:
                continue
            with self.assertRaisesRegex(ValueError, "E_DTB_LIFETIME"):
                r.validate(*r.example(typ=k))
        self.assertEqual(r.validate(*r.example(typ=9))["sector_count"], 2)

    def test_coverage(self):
        found = r.summary()
        self.assertEqual((found["accepted"], found["rejected"]), (180, 741))
        self.assertFalse(found["device_verified"] or found["hob_emitted"] or found["bootable"])
        self.assertIsNone(found["actual_ramdisk_published"])
        self.assertEqual(found["type4_control"], "rejected")

    def test_stages(self):
        case, maps = r.example()
        for n in range(3):
            for k in ("time_ns", "epoch", "stage"):
                wrong = copy.deepcopy(maps)
                wrong[n][k] = False
                with self.assertRaises(ValueError):
                    r.validate(case, wrong)
            for bad in (maps[:n], maps + [maps[n]], maps[::-1]):
                with self.assertRaises(ValueError):
                    r.validate(case, bad)

    def test_multiple_rows_per_map(self):
        case, views = r.example(pages=5, step=40)
        lo = case["evidence"]["copy_start"]
        for n in range(1, 5):
            r.replace_map(
                views[0], r.desc(9, lo, n, step=40) + r.desc(9, lo + n * 4096, 5 - n, step=40)
            )
            self.assertGreater(r.validate(case, views)["fdt_bytes"], 4 * 4096)
            for typ in (0, 4, 7, 10):
                r.replace_map(
                    views[0], r.desc(9, lo, n, step=40) + r.desc(typ, lo + n * 4096, 5 - n, step=40)
                )
                with self.assertRaises(ValueError):
                    r.validate(case, views)

    def test_order_before_lookup(self):
        case, maps = r.example()
        case["evidence"]["table_ns"] = maps[0]["time_ns"] = 251
        with self.assertRaisesRegex(ValueError, "E_TABLE_LOOKUP"):
            r.validate(case, maps)

    def test_guid_endian(self):
        case, maps = r.example()
        vendor = r.uuid.UUID(bytes_le=r.GUID)
        raw = r.PAIR.pack(vendor.bytes, case["evidence"]["copy_start"])
        r.replace_table(maps[1], raw)
        with self.assertRaises(ValueError):
            r.validate(case, maps)

    def test_binding_aliases(self):
        case, maps = r.example()
        lo = case["evidence"]["copy_start"]
        for off in (0, 1, 4095):
            raw = r.PAIR.pack(r.GUID, lo) + r.PAIR.pack(bytes([3]) * 16, lo + off)
            r.replace_table(maps[1], raw)
            with self.assertRaisesRegex(ValueError, "E_BINDING"):
                r.validate(case, maps)

    def test_boot_exit_does_not_release_copy(self):
        case, maps = r.example()
        for k in (3, 4, 7, 10, 11):
            r.replace_map(maps[-1], r.desc(k, case["evidence"]["copy_start"], 1))
            with self.assertRaisesRegex(ValueError, "E_DTB_LIFETIME"):
                r.validate(case, maps)

    def test_tail_stays_protected(self):
        for length in (1, 511, 513, 2049):
            case, maps = r.example(length)
            goal = r.validate(case, maps)
            self.assertEqual(goal["padding_bytes"], (-length) % 512)
            case["evidence"]["owner_size"] = length
            with self.assertRaisesRegex(ValueError, "E_HOB_OWNER"):
                r.validate(case, maps)

    def test_descriptor_limit(self):
        case, maps = r.example()
        for stride in (0, 1, 8, 12, 32, 39, 41, 4097):
            maps[0]["stride"] = stride
            with self.assertRaises(ValueError):
                r.validate(case, maps)

    def test_slot_limit(self):
        case, maps = r.example()
        base = r.PAIR.pack(r.GUID, case["evidence"]["copy_start"])
        for count in (1024, 1025):
            extras = b"".join(r.PAIR.pack(i.to_bytes(16, "little"), i * 8) for i in range(1, count))
            r.replace_table(maps[0], base + extras)
            if count == 1024:
                r.validate(case, maps)
            else:
                with self.assertRaisesRegex(ValueError, "E_SIZE"):
                    r.validate(case, maps)

    def test_ctypes(self):
        self.assertEqual(n.c.sizeof(n.Stage), 56)
        self.assertEqual(n.Stage.map_bytes.offset, 40)
        self.assertEqual(n.Stage.stage.offset, 52)
        self.assertEqual(r.PAIR.size, 24)
        self.assertEqual(r.DESC.size, 40)
