"""Passive detached evidence only. All records are made locally and contain no payloads."""
from copy import deepcopy
import io
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools import dma_coverage as dc, ufs_handoff_demo as logs

Q = dc.SUB
sha = dc.rec.digest


class DmaCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.packet, cls.original = dc.synthetic(page=16384, bank="Bank1", mode="mcq")

    def setUp(self):
        self.doc = deepcopy(self.original)

    def reject(self, code=None, *, packet=None, doc=None):
        result = dc.replay(packet or self.packet, self.doc if doc is None else doc)
        self.assertEqual(result["status"], "blocked")
        if code:
            self.assertEqual(result["reasons"], [code])
        self.assertNotIn("counts", result)
        self.assertIsNone(result["hardware_subpages"])
        self.assertFalse(result["smmu_programmed"])
        self.assertFalse(result["dma_authorized"])
        self.assertEqual(result["issued_commands"], 0)
        self.assertFalse(result["device_verified"])
        return result

    def edit_snapshot(self, doc, which, index, **fields):
        sample = doc["samples"][which]
        sample["observations"][index].update(fields)
        sample["observations_sha256"] = dc.canonical(sample["observations"])

    def test_all_supported_pairs_and_every_missing_interval(self):
        data = dc.report()
        self.assertEqual((data["example_count"], data["missing_subpage_controls"]), (16, 94))
        for name, row in data["checks"].items():
            with self.subTest(name=name):
                page = int(name.split("-")[0])
                parts = page//Q
                self.assertEqual(row["covered_subpages"], 16+parts)
                self.assertEqual(row["descriptor_subpages"], parts)
                self.assertEqual(row["absent_guard_subpages"], 2*parts)
                self.assertEqual(row["xnu_buffer_pages"], 1+65536//page)
                self.assertEqual(row["lease_bytes"], (16+3*parts)*Q)
                self.assertEqual(row["events"], 4)
                self.assertEqual(row["event_payload_subpage_visits"], 38)
                self.assertEqual(row["log_read_bytes"], 37*Q)
        self.assertEqual(data["issued_mappings"], 0)
        self.assertIsNone(data["hardware_capacity_bytes"])

    def test_partial_payload_still_requires_complete_parent_pages(self):
        packet, doc = dc.synthetic(chunks=(1,))
        result = dc.replay(packet, doc)
        self.assertEqual(result["counts"]["event_payload_subpage_visits"], 2)
        self.assertEqual(result["counts"]["payload_subpages"], 16)
        self.edit_snapshot(doc, 1, 23, observed="missing")
        self.reject("E_DMA_HOLE", packet=packet, doc=doc)

    def test_coverage_requires_all_four_guard_parts(self):
        for index in (0, 1, 2, 3, 24, 25, 26, 27):
            with self.subTest(index=index):
                doc = deepcopy(self.doc)
                self.edit_snapshot(doc, 0, index, observed="covered")
                self.reject("E_DMA_GUARD_VISIBLE", doc=doc)

    def test_one_reserved_byte_blocks_even_an_unused_tail(self):
        packet, doc = dc.synthetic(chunks=(1,))
        end = doc["protected"][-1]["start"]
        doc["protected"].insert(-1, dict(kind="reserved", start=end-1, size=1))
        self.reject("E_DMA_PROTECTED_OVERLAP", packet=packet, doc=doc)

    def test_one_table_subpage_blocks_whole_parent(self):
        begin = self.doc["protected"][1]["start"]+4*Q
        self.doc["protected"].insert(-1, dict(kind="table-storage", start=begin+Q, size=Q))
        self.reject("E_DMA_PROTECTED_OVERLAP")

    def test_unobserved_table_storage_and_short_guard_rejected(self):
        for key in (0, 1, 2):
            doc = deepcopy(self.doc)
            del doc["protected"][key]
            self.reject("E_DMA_PROTECTION_INCOMPLETE", doc=doc)
        self.doc["protected"][1]["size"] = Q
        self.reject("E_DMA_GUARD_SIZE")

    def test_interval_shape_and_width(self):
        for fields, reason in (({"bytes": Q-1}, "E_DMA_SIZE"), ({"bytes": Q*2}, "E_DMA_SIZE"),
                               ({"physical": 1}, "E_DMA_SIZE"), ({"bus": dc.m.MAX}, "E_DMA_BUS_RANGE"),
                               ({"physical": 1 << 36}, "E_DMA_PA_RANGE"),
                               ({"part": True}, "E_DMA_POSITION"), ({"page": 0}, "E_DMA_POSITION")):
            with self.subTest(fields=fields):
                doc = deepcopy(self.doc)
                self.edit_snapshot(doc, 1, 6, **fields)
                self.reject(reason, doc=doc)

    def test_alias_and_page_permutation(self):
        for key in ("physical", "bus"):
            doc = deepcopy(self.doc)
            val = doc["samples"][0]["observations"][4][key]
            self.edit_snapshot(doc, 0, 5, **{key: val})
            self.reject("E_DMA_ALIAS", doc=doc)
        rows = self.doc["samples"][0]["observations"]
        rows[5], rows[6] = rows[6], rows[5]
        self.reject("E_DMA_POSITION")

    def test_truncated_high_physical_address_is_not_a_32bit_translation(self):
        for index in range(4, 8):
            doc = deepcopy(self.doc)
            word = doc["samples"][0]["observations"][index]["physical"]
            self.assertGreaterEqual(word, 1 << 32)
            self.edit_snapshot(doc, 0, index, physical=word & 0xffffffff)
            self.reject("E_DMA_PA_MISMATCH", doc=doc)

    def test_low_bit_copy_is_ambiguous_even_with_a_wide_aperture(self):
        ctx = dc.uf.context(*self.packet[:3], kind="synthetic")
        norm = dc.uf.normalize(ctx, dc.rec.parse_json(self.packet[3]))
        norm["pages"] = [(pa, pa & 0xffffffff) for pa, _ in norm["pages"]]
        for bits in (32, 36):
            with self.subTest(bits=bits), self.assertRaisesRegex(ValueError, "E_DMA_TRUNCATION"):
                profile = dict(self.doc["profile"], iova_bits=bits)
                norm["session"]["address_bits"] = 32 if bits == 32 else 64
                dc.profile(profile, norm)

    def test_attribute_drift_is_visible_even_with_equal_generation_counters(self):
        attr = sha(b"changed-attributes")
        self.edit_snapshot(self.doc, 1, 4, attribute_tag=attr)
        self.reject("E_DMA_MIXED_ATTRIBUTES")
        for part in range(1, 4):
            self.edit_snapshot(self.doc, 1, 4+part, attribute_tag=attr)
        self.reject("E_DMA_CHANGED")

    def test_guard_cannot_have_attributes_of_a_live_translation(self):
        self.edit_snapshot(self.doc, 0, 3, attribute_tag=sha(b"not-absent"))
        self.reject("E_DMA_GUARD_VISIBLE")

    def test_identity_observation_required_even_for_matching_numbers(self):
        packet, doc = dc.synthetic(translation="direct")
        self.assertEqual(dc.replay(packet, doc)["status"], "synthetic-only")
        doc["profile"]["translation_observed"] = "bypass"
        self.reject("E_DMA_PATH", packet=packet, doc=doc)

    def test_controller_iova_and_pa_widths_are_separate(self):
        for key, value, code in (("physical_bits", 32, "E_DMA_WIDTH"), ("physical_bits", 34, "E_DMA_WIDTHS"),
                                 ("iova_bits", 64, "E_DMA_WIDTHS"), ("region", "upper", "E_DMA_GRANULE"),
                                 ("granule_bytes", 16384, "E_DMA_GRANULE")):
            doc = deepcopy(self.doc)
            doc["profile"][key] = value
            self.reject(code, doc=doc)
        packet, doc = dc.synthetic(translation="direct", bank="Bank1")
        doc["profile"]["iova_bits"] = 32
        self.reject("E_DMA_WIDTH", packet=packet, doc=doc)

    def test_same_endpoints_do_not_prove_no_intervening_change(self):
        self.assertEqual(self.doc["samples"][0]["observations"], self.doc["samples"][1]["observations"])
        for key, value in (("changes", 2), ("lost", 1), ("faults", 1), ("aliases", 1),
                           ("changes", False), ("continuous", False), ("observed_events", 3)):
            doc = deepcopy(self.doc)
            doc["interval"][key] = value
            self.reject(doc=doc)
        self.doc["events"][2]["generation_after"] += 1
        self.reject("E_DMA_GENERATION")

    def test_after_snapshot_generation_and_unknown_context(self):
        for key, value in (("prepared", False), ("poisoned", True), ("detached", True),
                           ("generation", 0), ("generation", 12), ("scope_tag", sha(b"other")),
                           ("observations_sha256", sha(b"unrelated"))):
            doc = deepcopy(self.doc)
            doc["samples"][1][key] = value
            self.reject(doc=doc)
        self.doc["samples"].pop()
        self.reject("E_DMA_SNAPSHOTS")

    def test_continuous_observation_brackets_the_whole_sequence(self):
        for phase, key, stamp in ((0, "first_ns", self.doc["events"][0]["first_ns"]),
                                  (1, "last_ns", self.doc["events"][-1]["last_ns"]),
                                  (0, "first_ns", self.doc["binding"]["lease"]["lease_ns"]),
                                  (1, "last_ns", self.doc["binding"]["lease"]["release_ns"])):
            doc = deepcopy(self.doc)
            doc["samples"][phase]["at_ns"] = doc["interval"][key] = stamp
            self.reject("E_DMA_TIME", doc=doc)

    def test_completions_bound_by_token_time_size_and_guard(self):
        for key in ("index", "request_token", "completion_token", "first_ns", "last_ns",
                    "descriptor_bus", "payload_bus", "payload_bytes", "payload_subpages",
                    "guard_before_sha256", "guard_after_sha256", "event_sha256", "observations_sha256"):
            with self.subTest(key=key):
                doc = deepcopy(self.doc)
                row = doc["events"][-1]
                row[key] = row[key]+1 if type(row[key]) is int else sha(b"different")
                self.reject(doc=doc)
        self.doc["events"].pop()
        self.reject("E_DMA_MISSING_EVENT")

    def test_resealed_mixed_round_or_ufs_receipt(self):
        for key, field in (("identity", "boot_id"), ("queue", "epoch"), ("queue", "qid"),
                           ("lease", "bank"), ("lease", "release_ns")):
            doc = deepcopy(self.doc)
            doc["binding"][key][field] = "another"
            self.reject("E_DMA_BINDING", doc=doc)
        self.doc["binding"]["ufs_sha256"] = sha(b"old")
        self.reject("E_DMA_BINDING")

    def test_existing_ufs_validation_cannot_be_bypassed(self):
        log = dc.rec.parse_json(self.packet[3])
        log["events"][-1]["received_bytes"] -= 1
        changed = dc.rec.encode(log).encode()
        changed_hash = sha(changed)
        self.doc["binding"]["ufs_sha256"] = changed_hash
        self.doc["events"][-1]["event_sha256"] = dc.canonical(log["events"][-1])
        self.reject("E_UFS_UNFINISHED", packet=(*self.packet[:3], changed, changed_hash))

    def test_external_hash_pins_and_no_handoff_only_fallback(self):
        data = dc.rec.encode(self.doc).encode()
        for packet, digest in ((self.packet, sha(b"wrong")), ((*self.packet[:-1], sha(b"wrong")), sha(data)),
                               (logs.bundle(handoff_only=True), sha(data))):
            result = dc.evaluate(*packet, data, digest, kind="synthetic")
            self.assertEqual(result["status"], "blocked")
            self.assertNotIn("counts", result)
        partial = logs.bundle(handoff_only=True)
        ctx = dc.uf.context(*partial[:3], kind="synthetic", handoff_only=True)
        with self.assertRaisesRegex(ValueError, "E_DMA_XNU"):
            dc.compare(ctx, dc.rec.parse_json(partial[3]), partial[4], self.doc)

    def test_capture_does_not_promote_synthetic_or_publish_private_data(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            for name, value in self.packet[1].items():
                (folder/name).write_bytes(value)
            (folder/"record.json").write_bytes(self.packet[0])
            (folder/"ufs-log.json").write_bytes(self.packet[3])
            raw = dc.rec.encode(dc.template()).encode()
            (folder/"smmu-coverage.json").write_bytes(raw)
            with redirect_stdout(io.StringIO()) as capture:
                status = dc.main(["--capture", str(folder), "--manifest-sha256", self.packet[2],
                                  "--log-sha256", self.packet[4], "--coverage-sha256", sha(raw)])
            text = capture.getvalue()
            self.assertEqual(status, 2)
            self.assertNotIn(temp, text)
            self.assertNotIn(self.doc["profile"]["scope_tag"], text)
            self.assertEqual(dc.rec.parse_json(text.encode())["status"], "blocked")

    def test_public_template_contains_no_physical_or_bus_values(self):
        doc = dc.template()
        self.assertIsNone(doc["samples"][0]["observations"][0]["physical"])
        self.assertIsNone(doc["samples"][0]["observations"][0]["bus"])
        self.assertIsNone(doc["profile"]["scope_tag"])
        self.reject(doc=doc)

    def test_unknown_fields_and_extra_observations(self):
        self.doc["events"][1]["private"] = "not-to-be-returned"
        out = self.reject("E_DMA_EVENT")
        self.assertNotIn("not-to-be-returned", str(out))
        del self.doc["events"][1]["private"]
        rows = self.doc["samples"][0]["observations"]
        rows.append(deepcopy(rows[-1]))
        self.reject("E_DMA_PAGE_COUNT")
