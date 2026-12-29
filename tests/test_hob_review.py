"""Ordinary detached metadata and synthetic trees only. Never build a HOB or an initrd."""
import ctypes
from copy import deepcopy
import unittest

from tools import hob_review as h, hob_review_native as native

M = h.mu.M


def changed_packet(packet, field, **changes):
    doc = h.rec.parse_json(packet[-2])
    doc[field].update(changes)
    raw = h.examples.serialize(doc)
    return (*packet[:-2], raw, h.rec.digest(raw))


def rejected_case(sample, edits):
    return dict(sample, evidence=dict(sample["evidence"], **edits))


class HobReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.packet = h.synthetic()
        cls.normal = h.normalize(*cls.packet, kind="synthetic")
        cls.obs = cls.normal["evidence"]

    def refused(self, packet, reason=None):
        result = h.evaluate(*packet, kind="synthetic")
        self.assertEqual(result["status"], "blocked")
        self.assertNotIn("counts", result)
        if reason:
            self.assertEqual(result["reasons"], [reason])
        for field in ("actual_entry_hob", "actual_initrd_bytes", "actual_base_tree",
                      "actual_table_installed", "actual_ramdisk_published"):
            self.assertIsNone(result[field])
        self.assertFalse(result["device_verified"])
        self.assertFalse(result["media_accessed"])
        self.assertFalse(result["hob_emitted"])

    def test_all_receipts_are_fictional_and_complete(self):
        report = h.report()
        self.assertEqual(len(report["examples"]), 16)
        self.assertEqual(len(report["negative_controls"]), 3)
        self.assertFalse(report["bootable"])
        self.assertIsNone(report["actual_entry_hob"])
        self.assertIsNone(report["actual_ramdisk_published"])
        for name, out in report["examples"].items():
            self.assertEqual(out["padding_bytes"], 0 if name.endswith("-aligned") else 493)
            self.assertEqual(out["rounded_bytes"], out["source_bytes"]+out["padding_bytes"])
            self.assertEqual(out["sector_count"], out["last_sector"]+1)
            self.assertEqual(out["sector_count"]*512, out["rounded_bytes"])

    def test_configuration_alone_is_never_a_hob(self):
        self.refused(changed_packet(self.packet, "entry", entry_arg_guid_matches=0), "E_HOB_ENTRY")
        doc = h.rec.parse_json(self.packet[-2])
        del doc["entry"]
        raw = h.examples.serialize(doc)
        self.refused((*self.packet[:-2], raw, h.rec.digest(raw)), "E_HOB_FIELDS")

    def test_duplicate_entry_or_noncanonical_length(self):
        for count, length in ((2, 8), (1, 0), (1, 7), (1, 9), (1, 16)):
            self.refused(changed_packet(self.packet, "entry", entry_arg_guid_matches=count,
                                        value_bytes=length), "E_HOB_ENTRY")

    def test_x0_must_be_the_origin_not_the_copy(self):
        copy = self.obs["copy_start"]
        self.assertNotEqual(self.obs["origin_start"], copy)
        self.refused(changed_packet(self.packet, "entry", x0=copy), "E_HOB_ORIGIN")
        self.refused(changed_packet(self.packet, "origin", handoff_x0=copy), "E_HOB_ORIGIN")

    def test_missing_or_ambiguous_table(self):
        for n in (0, 2):
            self.refused(changed_packet(self.packet, "table", fdt_guid_matches=n), "E_HOB_SOURCE")
        self.refused(changed_packet(self.packet, "table", copy_start=self.obs["origin_start"]), "E_HOB_DXE")

    def test_copy_allocation_must_match_exact_efi_page_count(self):
        for n in (1, self.obs["copy_size"]-1, self.obs["copy_size"]+4096, 16*h.PAGE+1):
            self.refused(changed_packet(self.packet, "copy", allocated_bytes=n))

    def test_original_and_copy_observations_are_independent(self):
        for index in (3, 4):
            packet = list(self.packet)
            packet[index] = packet[index][:-1]+b"\xff"
            self.refused(packet, "E_HOB_FDT_COPY")
            packet[index] = packet[index][:-1]
            self.refused(packet, "E_HOB_FDT_COPY")
            packet[index] = None
            self.refused(packet, "E_HOB_FDT_COPY")

    def test_existing_live_tree_hash_cannot_be_replaced(self):
        packet = list(deepcopy(self.packet))
        packet[1]["live.dtb"] = packet[3] = packet[4] = h.minimal()["live"]
        self.refused(packet, "E_HOB_RECEIPT")

    def test_unrelated_round_or_fdt_is_rejected_in_each_role(self):
        for field in h.ROLES:
            for name in ("identity_sha256", "fdt_sha256"):
                self.refused(changed_packet(self.packet, field, **{name: h.rec.digest(b"other")}),
                             "E_HOB_ROLE_BINDING")

    def test_origin_cached_and_ambiguous_format_are_rejected(self):
        self.refused(changed_packet(self.packet, "origin", fresh=False), "E_HOB_ALTERNATE")
        self.refused(changed_packet(self.packet, "origin", fresh=1), "E_HOB_ALTERNATE")
        self.refused(changed_packet(self.packet, "chosen", alternate_path="unknown"), "E_HOB_ALTERNATE")
        self.refused(changed_packet(self.packet, "chosen", source="packed"), "E_HOB_ROLE_BINDING")
        self.refused(changed_packet(self.packet, "entry", source="configuration-table"), "E_HOB_ROLE_BINDING")

    def test_efi_and_hob_order_are_independent(self):
        for stamp in (1500, 2500):
            data = h.evaluate(*changed_packet(self.packet, "entry", lookup_ns=stamp), kind="synthetic")
            self.assertEqual(data["status"], "synthetic-only")
        for stamp in (1000, 3000, 4000):
            self.refused(changed_packet(self.packet, "entry", lookup_ns=stamp), "E_HOB_ORDER")

    def test_stale_external_anchor_and_resealed_other_session(self):
        alternate = h.synthetic(page=4096)
        self.refused((*self.packet[:-1], h.rec.digest(b"old")), "E_HOB_DIGEST")
        self.refused((*self.packet[:5], *alternate[5:]), "E_HOB_LINK")
        result = h.evaluate(*self.packet, kind="capture")
        self.assertEqual(result["status"], "blocked")

    def test_sector_remainders_and_one_byte_short_owners(self):
        for width in (1, 2):
            for length in range(1, 513):
                case = h.minimal(length, width, offset=7)
                out = h.review(case)
                self.assertEqual((out["rounded_bytes"], out["last_sector"]), (512, 0))
                self.assertEqual(out["padding_bytes"], 512-length)
                with self.assertRaisesRegex(ValueError, "E_HOB_OWNER"):
                    h.review(rejected_case(case, {"owner_size": 511}))

    def test_round_length_instead_of_absolute_address(self):
        case = h.minimal(512, offset=3)
        self.assertNotEqual(case["evidence"]["observed_end"] % 512, 0)
        self.assertEqual(h.review(case)["padding_bytes"], 0)
        case = h.minimal(509, offset=3)
        self.assertEqual(case["evidence"]["observed_end"] % 512, 0)
        self.assertEqual(h.review(case)["padding_bytes"], 3)

    def test_last_sector_touching_rounded_end_is_valid(self):
        case = h.minimal(513)
        end = case["evidence"]["observed_start"]+1024
        self.assertEqual(h.review(dict(case, denied=[(end, 1)]))["last_sector"], 1)
        with self.assertRaisesRegex(ValueError, "E_HOB_DENIED"):
            h.review(dict(case, denied=[(end-1, 1)]))

    def test_tail_must_have_independent_observation_and_exact_ownership(self):
        self.refused(changed_packet(self.packet, "chosen", padding_evidence="none-required"), "E_HOB_PADDING")
        self.refused(changed_packet(self.packet, "chosen", padding_bytes=492), "E_HOB_PADDING")
        self.refused(changed_packet(self.packet, "chosen", reserved_bytes=self.obs["owner_size"]+1),
                     "E_HOB_LIVE_OWNER")
        self.refused(changed_packet(self.packet, "chosen", end=self.obs["observed_end"]+1), "E_HOB_INITRD")

    def test_all_three_regions_disjoint_and_address_limits(self):
        case = h.minimal()
        for start in (0, M-8, M+4, 4*h.mu.G-8, 4*h.mu.G):
            with self.assertRaisesRegex(ValueError, "E_HOB_ORIGIN"):
                h.review(rejected_case(case, dict(origin_start=start, entry_x0=start, handoff_x0=start)))
        for start in (0, 3*M, 8*M+1, h.MAX-4095):
            with self.assertRaisesRegex(ValueError, "E_HOB_COPY"):
                h.review(rejected_case(case, dict(copy_start=start, table_copy=start, live_copy=start)))
        for start in (3*M, 8*M):
            with self.assertRaisesRegex(ValueError, "E_HOB_OWNER"):
                h.review(h.minimal(start=start))

    def test_zero_length_or_uint64_rounded_overflow(self):
        with self.assertRaisesRegex(ValueError, "E_HOB_INITRD"):
            h.review(h.minimal(0))
        with self.assertRaisesRegex(ValueError, "E_HOB_PADDING"):
            h.review(h.minimal(1, start=h.MAX-1))
        self.assertEqual(h.review(h.minimal(512, start=h.MAX-512))["rounded_bytes"], 512)

    def test_address_cells_and_endianness(self):
        for width in (1, 2):
            for length in (1, 512, 513, 65535):
                # Avoid a palindromic end cell (e.g. 0x01000001), whose byte reversal is identical.
                case = h.minimal(length, width, offset=3)
                self.assertEqual(h.review(case)["source_bytes"], length)
                nodes, _ = h.fdt.parse_dtb(case["origin"])
                props = {k: v.props for k, v in nodes.items()}
                value = props["/chosen"][h.END]
                self.assertNotEqual(value, value[::-1])
                props["/chosen"][h.END] = value[::-1]
                tree = h.mu.build_dtb(props, [])
                with self.assertRaises(ValueError):
                    h.review(dict(case, live=tree, origin=tree, copy=tree))

    def test_chosen_ambiguity_and_mixed_cell_width(self):
        case = h.minimal()
        nodes, _ = h.fdt.parse_dtb(case["origin"])
        props = {k: v.props for k, v in nodes.items()}
        for path in ("/chosen@0", "/other"):
            data = deepcopy(props)
            data[path] = {h.START: h.mu.u64(1)}
            with self.assertRaises(ValueError):
                h.cells(h.mu.build_dtb(data, []))
        props["/chosen"][h.START] = h.mu.u32(1)
        with self.assertRaises(ValueError):
            h.cells(h.mu.build_dtb(props, []))

    def test_original_handoff_without_extra_material_does_not_imply_publication(self):
        packet = h.examples.bundle()
        self.assertEqual(h.hr.evaluate(*packet, kind="synthetic")["status"], "synthetic-only")
        with self.assertRaises(ValueError):
            h.cells(packet[1]["live.dtb"])
        self.refused((*packet, *self.packet[3:]), "E_HOB_LINK")

    def test_no_unrecognized_or_sensitive_fields(self):
        packet = changed_packet(self.packet, "entry", unrelated="PRIVATE")
        self.refused(packet, "E_HOB_ROLE_FIELDS")
        self.assertNotIn("PRIVATE", str(h.evaluate(*packet, kind="synthetic")))
        self.refused(changed_packet(self.packet, "entry", entry_arg_guid_matches=True), "E_HOB_UINT")

    def test_native_layout_and_reference_denials_without_compiler(self):
        self.assertEqual([ctypes.sizeof(t) for t in (native.Evidence, native.Span, native.Result)], [248, 16, 48])
        self.assertEqual([name for name, _ in native.Evidence._fields_], h.KEYS)
        for sample in native.negatives():
            with self.assertRaises(ValueError):
                h.review(sample)
