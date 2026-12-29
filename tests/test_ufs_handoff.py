"""Detached UFS observations only. Never evaluate a filesystem or issue I/O."""
from copy import deepcopy
from pathlib import Path
import struct
import tempfile
import unittest

from tools import handoff_record_demo as receipt
from tools import ufs_handoff as u
from tools import ufs_handoff_demo as demo


class UfsHandoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = receipt.bundle()
        cls.ctx = u.context(*cls.inputs, kind="synthetic")

    def setUp(self):
        self.log = demo.sample(self.ctx, mode="mcq")

    def result(self, doc):
        raw = receipt.serialize(doc)
        return u.evaluate(*self.inputs, raw, u.rec.digest(raw), kind="synthetic")

    def reject(self, doc, code=None):
        out = self.result(doc)
        self.assertEqual(out["status"], "blocked")
        if code:
            self.assertEqual(out["reasons"], [code])
        self.assertNotIn("counts", out)
        self.assertFalse(out["device_verified"])
        self.assertEqual(out["issued_commands"], 0)
        self.assertIsNone(out["hardware_capacity_bytes"])
        self.assertIsNone(out["hardware_read_bytes"])

    def relocate(self, doc, target):
        dma = doc["dma"]
        delta = target-dma["lease_start"]
        dma["lease_start"] += delta
        dma["lease_end"] += delta
        for page in dma["pages"]:
            page["physical"] += delta

    def test_full_matrix_and_partial_scope(self):
        r = demo.report()
        self.assertEqual(r["example_count"], 32)
        for name, case in r["checks"].items():
            with self.subTest(name=name):
                self.assertEqual(case["read_count"], 3)
                self.assertEqual(case["read_bytes"], 37*4096)
                self.assertEqual(case["capacity_bytes"], 256*u.mu.M)
                self.assertEqual(case["protected_bytes"], 65536+(3*int(name.split("-")[0])))
        packet = demo.bundle(handoff_only=True)
        out = u.evaluate(*packet, handoff_only=True, kind="synthetic")
        self.assertFalse(out["xnu_overlap_checked"])
        self.assertFalse(out["hardware_transport"])
        self.assertFalse(out["dma_authorized"])
        self.assertEqual(u.evaluate(*packet, kind="synthetic")["status"], "blocked")

    def test_identity_epoch_and_media_generation(self):
        for key, value in (("boot_id", "other"), ("build", "26C5035r"), ("board", "other")):
            doc = deepcopy(self.log)
            doc["identity"][key] = value
            self.reject(doc, "E_UFS_IDENTITY")
        for group in ("queue", "dma", "slice"):
            for key in ("epoch", "media", "lun"):
                doc = deepcopy(self.log)
                doc[group][key] += 1
                self.reject(doc, "E_UFS_EPOCH")
        doc = deepcopy(self.log)
        for group in ("queue", "dma", "slice"):
            doc[group]["lun"] = 128
        self.reject(doc, "E_UFS_SESSION")

    def test_missing_and_stale_external_links(self):
        for key in ("record_sha256", "handoff_sha256"):
            doc = deepcopy(self.log)
            doc[key] = u.rec.digest(b"different")
            self.reject(doc, "E_UFS_BINDING")
        packet = demo.bundle()
        self.assertEqual(u.evaluate(*packet[:-1], None, kind="synthetic")["status"], "blocked")
        self.assertEqual(u.evaluate(*packet[:-1], u.rec.digest(b"old"), kind="synthetic")["reasons"],
                         ["E_UFS_LOG_DIGEST"])

    def test_reject_unknown_queue_and_no_implicit_mcq(self):
        for key, value in (("mode", None), ("mode", "auto"), ("queues", 17), ("depth", 65),
                           ("qid", 16), ("sq_first", 64), ("cq_first", 64),
                           ("serial", False), ("idle_before", False), ("idle_after", False)):
            doc = deepcopy(self.log)
            doc["queue"][key] = value
            self.reject(doc)
        legacy = demo.sample(self.ctx, mode="legacy")
        legacy["queue"]["depth"] = 33
        self.reject(legacy, "E_UFS_QUEUE")

    def test_mcq_indices_wrap_independently(self):
        events = self.log["events"]
        self.assertEqual([r["sq_slot"] for r in events], [63, 0, 1, 2])
        self.assertEqual([r["cq_slot"] for r in events], [62, 63, 0, 1])
        self.assertTrue(self.result(self.log)["xnu_overlap_checked"])
        for key in ("sq_slot", "cq_slot"):
            bad = deepcopy(self.log)
            bad["events"][1][key] += 1
            self.reject(bad, "E_UFS_QUEUE_POSITION")

    def test_capacity_and_completion_are_both_required(self):
        for last, size in ((0, 4096), (u.m.MAX, 4096), (1 << 27, 4096), (65535, 512)):
            doc = deepcopy(self.log)
            raw = struct.pack(">QI20x", last, size)
            doc["capacity16_hex"] = raw.hex()
            doc["slice"]["capacity_sha256"] = u.rec.digest(raw)
            self.reject(doc, "E_UFS_CAPACITY")
        for key, value in (("received_bytes", 31), ("finished", False), ("lba", 1),
                           ("blocks", 1), ("index", 0), ("operation", "read-10")):
            doc = deepcopy(self.log)
            doc["events"][0][key] = value
            self.reject(doc)
        self.reject(dict(self.log, capacity16_hex="00"), "E_UFS_WIRE")

    def test_explicit_slice_is_never_the_whole_lun(self):
        for field, value in (("slice_first", 0), ("slice_end", 65536), ("slice_first", 1),
                             ("requested_blocks", 0), ("first_read", 4095),
                             ("requested_blocks", u.m.MAX), ("protected_lba", []),
                             ("source", "unknown")):
            doc = deepcopy(self.log)
            doc["slice"][field] = value
            self.reject(doc)
        bad = deepcopy(self.log)
        bad["slice"]["protected_lba"].insert(1, dict(begin=500, end=501))
        self.reject(bad, "E_UFS_PROTECTED")

    def test_read_direction_and_block_continuity(self):
        for key, value in (("operation", "write-10"), ("direction", "to-device"),
                           ("operation", "read-16"), ("blocks", 17), ("lba", 0),
                           ("lba", u.m.MAX), ("lba", 1 << 64), ("blocks", True),
                           ("requested_bytes", 1), ("received_bytes", 1)):
            doc = deepcopy(self.log)
            doc["events"][1][key] = value
            self.reject(doc)
        self.reject(dict(self.log, events=self.log["events"][:-1]), "E_UFS_SHORT")

    def test_no_unknown_fields_or_storage_paths(self):
        for key in ("image", "partition_path", "command", "synthetic_flags"):
            self.reject(dict(self.log, **{key: "unsupported"}), "E_UFS_FIELDS")

    def test_stale_tag_or_serialization_fault(self):
        for key, value in (("tag", 0), ("completion_token", 1000), ("request_token", 1000),
                           ("epoch", 90), ("index", 1), ("media", 0), ("lun", 3),
                           ("prepared_ns", 3023), ("checked_ns", 3990), ("finished", 1),
                           ("cache_synchronized", False)):
            doc = deepcopy(self.log)
            doc["events"][1][key] = value
            self.reject(doc)
        for key, val in (("lease_ns", 3000), ("release_ns", 4000)):
            doc = deepcopy(self.log)
            doc["dma"][key] = val
            self.reject(doc, "E_UFS_SESSION")

    def test_post_completion_fields_are_mode_specific(self):
        for mode in ("mcq", "legacy"):
            for position in (0, 3):
                for key, offset in (("completion_hex", 0), ("completion_hex", 16),
                                    ("response_hex", 2), ("response_hex", 7), ("response_hex", 12)):
                    doc = demo.sample(self.ctx, mode=mode)
                    event = doc["events"][position]
                    data = bytearray.fromhex(event[key])
                    data[offset] ^= 1
                    event[key] = data.hex()
                    self.reject(doc)

    def test_high_pa_requires_explicit_translation_for_32_bit_bus(self):
        direct = demo.sample(self.ctx, mode="legacy", translation="direct")
        direct["dma"]["address_bits"] = 32
        self.reject(direct, "E_UFS_BUS_WIDTH")
        self.assertEqual(self.log["dma"]["address_bits"], 32)
        self.assertGreater(self.log["dma"]["lease_start"], 1 << 32)
        self.assertEqual(self.result(self.log)["status"], "synthetic-only")
        for key, value in (("translation", None), ("translation", "direct"),
                           ("address_bits", 48), ("exclusive", False), ("bank", "Bank2")):
            bad = deepcopy(self.log)
            bad["dma"][key] = value
            self.reject(bad)

    def test_guarded_bus_limit_and_gaps(self):
        pg = self.log["dma"]["page"]
        for endpoint in (1 << 32, 1 << 64):
            doc = deepcopy(self.log)
            doc["dma"]["address_bits"] = 32 if endpoint == (1 << 32) else 64
            pages = doc["dma"]["pages"]
            for i, row in enumerate(pages):
                row["bus"] = endpoint-(len(pages)-i)*pg
            self.reject(doc, "E_UFS_BUS_WIDTH")
        for field in ("physical", "bus"):
            doc = deepcopy(self.log)
            doc["dma"]["pages"][2][field] += pg
            self.reject(doc, "E_UFS_TRANSLATION")

    def test_static_holes_pool_tail_and_xnu_owned_pages(self):
        p = u.mu.policy()
        pg = self.log["dma"]["page"]
        dangerous = [p["heap"], p["main"], p["main"]+128*u.mu.M,
                     p["main"]+4*u.mu.G, p["banks"][2][0]]
        # The last 16 KiB guard alone intersects a dynamic reservation.
        dangerous.append(p["main"]+4*u.mu.G-65536-2*pg)
        for address in dangerous:
            with self.subTest(address=hex(address)):
                doc = deepcopy(self.log)
                self.relocate(doc, address)
                self.reject(doc, "E_UFS_EXCLUSION")

    def test_early_firmware_clipping_excludes_a_later_tail(self):
        packet = receipt.bundle(early=True)
        ctx = u.context(*packet, kind="synthetic")
        doc = demo.sample(ctx, mode="legacy")
        self.relocate(doc, u.mu.policy()["main"]+6*u.mu.G)
        raw = receipt.serialize(doc)
        r = u.evaluate(*packet, raw, u.rec.digest(raw), kind="synthetic")
        self.assertEqual(r["reasons"], ["E_UFS_EXCLUSION"])

    def test_guard_digest_and_alignment(self):
        doc = deepcopy(self.log)
        doc["events"][2]["guard_after_sha256"] = u.rec.digest(b"guard-changed")
        self.reject(doc, "E_UFS_UNFINISHED")
        for key, value in (("lease_end", u.m.MAX), ("lease_start", 33),
                           ("page", 4096), ("source", "assumed")):
            doc = deepcopy(self.log)
            doc["dma"][key] = value
            self.reject(doc)

    def test_reader_never_promotes_synthetic_or_writes_input(self):
        root = u.mu.ROOT/"build/ufs-handoff"
        root.mkdir(exist_ok=True, parents=True)
        raw, blobs, digest, data, log_digest = demo.bundle()
        with tempfile.TemporaryDirectory(dir=root) as local:
            path = Path(local)
            files = {"record.json": raw, **blobs, "ufs-log.json": data}
            for name, content in files.items():
                (path/name).write_bytes(content)
            result = u.capture(path, digest, log_digest)
            self.assertEqual(result["status"], "blocked")
            self.assertNotIn("counts", result)
            self.assertEqual(files, {f.name: f.read_bytes() for f in path.iterdir()})


if __name__ == "__main__":
    unittest.main()
