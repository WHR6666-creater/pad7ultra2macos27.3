"""Detached d205 records. Positive runs retain the explicit synthetic marker."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest

from tools import handoff_record as h
from tools import handoff_record_demo as demo
from tools import handoff_record_inputs as layer


mu, records, serialize = h.mu, h.records, demo.serialize


class HandoffRecord(unittest.TestCase):
    def setUp(self):
        self.raw, self.blobs, self.expected = demo.bundle(handoff_only=True)
        self.man = records.parse_json(self.raw)

    def result(self):
        return h.evaluate(self.raw, self.blobs, self.expected, kind="synthetic", handoff_only=True)

    def denied(self, reason):
        out = self.result()
        self.assertEqual(out["status"], "blocked")
        self.assertEqual(out["reasons"], [reason])
        self.assertNotIn("comparison", out)
        for key in ("xnu_owned_bytes", "runtime_free_bytes", "handoff_candidate_bytes"):
            self.assertIsNone(out[key])

    def update(self):
        self.raw = serialize(self.man)
        self.expected = records.digest(self.raw)

    def commit(self, name, data):
        self.blobs[name] = data
        self.man["files"][name] = records.digest(data)
        self.update()

    def trace(self):
        return records.parse_json(self.blobs["trace.json"])

    def snapshot(self):
        return records.parse_json(self.blobs["snapshot.json"])

    def replace_snapshot(self, doc):
        self.commit("snapshot.json", serialize(doc))
        trace = self.trace()
        trace["snapshot_sha256"] = records.digest(self.blobs["snapshot.json"])
        self.commit("trace.json", serialize(trace))

    def replace_dtb(self, body):
        dtb = mu.build_dtb(body, [])
        self.commit("live.dtb", dtb)
        doc = self.snapshot()
        doc["dtb"]["sha256"] = records.digest(dtb)
        self.replace_snapshot(doc)
        trace = self.trace()
        for field in ("dxe", "prepi"):
            trace[field]["dtb_sha256"] = records.digest(dtb)
        self.commit("trace.json", serialize(trace))

    def body(self):
        nodes, _ = mu.fdt.parse_dtb(self.blobs["live.dtb"])
        return {k: n.props for k, n in nodes.items()}

    def test_named_amounts_and_null_real_outcomes(self):
        out = h.demo()
        self.assertEqual(len(out["cases"]), 8)
        for k, v in out["cases"].items():
            self.assertEqual(v["located_pool_count"], 10)
            self.assertEqual(v["bank_bytes"]["Bank2"], 0)
            self.assertEqual(v["declared_bytes"], 12*mu.G)
            self.assertEqual(v["raw_bank1_bytes"], 8*mu.G)
            if "-early-" in k:
                self.assertEqual(v["candidate_bytes"], 5671157760)
            else:
                self.assertEqual(v["candidate_bytes"], 9076924416 if k.startswith("4096-") else 9076916224)
            if k.endswith("handoff"):
                self.assertNotIn("accounting", v)
            for goal in ("10", "11"):
                self.assertEqual(v["deficit_bytes"][goal], int(goal)*mu.G-v["candidate_bytes"])
        self.assertFalse(out["device_verified"])
        self.assertFalse(out["provenance_proven"])
        for key in ("xnu_owned_bytes", "runtime_free_bytes", "handoff_candidate_bytes"):
            self.assertIsNone(out[key])

    def test_no_promotion_and_legacy_revision_rejected(self):
        out = h.evaluate(self.raw, self.blobs, self.expected, kind="capture", handoff_only=True)
        self.assertEqual(out["reasons"], ["E_KIND"])
        self.man["identity"]["mu_revision"] = mu.OLD
        self.update()
        self.denied("E_TARGET")

    def test_alternate_board_compatible_not_allowed(self):
        snap = self.snapshot()
        snap["compatible"] = "XiaoMi,Xring_o1-o80-pad"
        self.replace_snapshot(snap)
        self.denied("E_BOARD_ALLOWLIST")
        self.assertIn("jinghu,synthetic", self.body()["/"])

    def test_real_identity_does_not_accept_other_compatible(self):
        # Exercise only the individual allowlist check, never relabel an FDT.
        ident = dict(self.man["identity"], kind="capture")
        doc = dict(self.snapshot(), kind="capture", compatible="XiaoMi,Xring_o1-o80-pad")
        with self.assertRaisesRegex(ValueError, "E_BOARD_ALLOWLIST"):
            h.memory.metadata(ident, doc, mu.policy())

    def test_all_five_handoff_files_required(self):
        for name in layer.BASE:
            with self.subTest(name=name):
                content = self.blobs.pop(name)
                self.denied("E_REQUIRED_FILES")
                self.blobs[name] = content
        self.assertEqual(h.evaluate(self.raw, self.blobs, self.expected,
                                    kind="synthetic")["reasons"], ["E_REQUIRED_FILES"])

    def test_external_digest_and_inner_digest(self):
        self.expected = records.digest(b"different-round")
        self.denied("E_MANIFEST_DIGEST")
        self.expected = records.digest(self.raw)
        self.blobs["trace.json"] += b"\n"
        self.denied("E_FILE_DIGEST")

    def test_no_duplicate_keys_or_alternate_path(self):
        self.raw = b'{"schema":1,' + self.raw[1:]
        self.expected = records.digest(self.raw)
        self.denied("json.duplicate")
        self.man["files"]["other-log"] = records.digest(b"extra")
        self.update()
        self.denied("E_MANIFEST_FILES")

    def test_same_default_end_still_requires_fresh_trace(self):
        origin = self.blobs["trace.json"]
        self.assertEqual(self.trace()["prepi"]["bank1_end"], 0x2ffffe000)
        for field, value in (("cache_hit", True), ("default_used", True), ("parse_ok", False),
                             ("mode", "fallback"), ("cache_hit", 0)):
            with self.subTest(field=field):
                doc = records.parse_json(origin)
                doc["prepi"][field] = value
                self.commit("trace.json", serialize(doc))
                self.denied("E_NO_FRESH_PARSE")

    def test_stages_monotonic_and_image_bound(self):
        initial = self.blobs["trace.json"]
        for stage, field, value, reason in (
                ("dxe", "monotonic_ns", 1000, "E_STAGE_ORDER"),
                ("final_efi", "monotonic_ns", 1, "E_STAGE_ORDER"),
                ("prepi", "mu_image_sha256", records.digest(b"earlier"), "E_PREPI_BINDING"),
                ("dxe", "copy_start", 4096, "E_DXE_BINDING"),
                ("final_efi", "map_key", 11, "E_EFI_BINDING"),
                ("prepi", "total_bytes", 13*mu.G, "E_HANDOFF_DISAGREEMENT")):
            with self.subTest(stage=stage, field=field):
                doc = records.parse_json(initial)
                doc[stage][field] = value
                self.commit("trace.json", serialize(doc))
                self.denied(reason)

    def test_odynram1_fields_bound_to_fdt(self):
        wire = self.blobs["odynram1.bin"]
        for offset in (0, 8, 16, 24):
            moved = bytearray(wire)
            moved[offset] ^= 1
            self.commit("odynram1.bin", bytes(moved))
            trace = self.trace()
            trace["wire_sha256"] = records.digest(moved)
            self.commit("trace.json", serialize(trace))
            self.denied("E_HANDOFF_DISAGREEMENT")

    def test_live_or_dynamic_edit_invalidates_trace(self):
        snap = self.snapshot()
        snap["live"][0]["size"] //= 2
        self.commit("snapshot.json", serialize(snap))
        self.denied("E_TRACE_FILES")

    def test_all_live_roles_and_known_owners_required(self):
        baseline = self.blobs["snapshot.json"]
        for missing in range(4):
            doc = records.parse_json(baseline)
            del doc["live"][missing]
            self.replace_snapshot(doc)
            self.denied("E_LIVE_INCOMPLETE")
        doc = records.parse_json(baseline)
        doc["live"][0]["owner"] = "unknown"
        self.replace_snapshot(doc)
        self.denied("E_UNKNOWN_OWNER")

    def test_pool_location_and_round_required(self):
        initial = self.blobs["snapshot.json"]
        for path in self.snapshot()["dynamic"]:
            snap = records.parse_json(initial)
            del snap["dynamic"][path]
            self.replace_snapshot(snap)
            self.denied("dynamic_reservation")
        snap = records.parse_json(initial)
        next(iter(snap["dynamic"].values()))["boot_id"] = "old-boot"
        self.replace_snapshot(snap)
        self.denied("E_OWNER_BINDING")

    def test_omitted_pool_node_cannot_authorize_extra_pages(self):
        body = self.body()
        doc = self.snapshot()
        key = next(iter(doc["dynamic"]))
        del body[key], doc["dynamic"][key]
        self.replace_snapshot(doc)
        self.replace_dtb(body)
        self.denied("E_MISSING_POOL")

    def test_fixed_presence_and_privacy(self):
        body = self.body()
        body["/chosen"]["bootargs"] = b"private-placeholder\0"
        self.replace_dtb(body)
        self.denied("E_DTB_REDACTION")
        del body["/chosen"]["bootargs"]
        del body[next(key for key in body if key.startswith("/reserved-memory/held@"))]
        self.replace_dtb(body)
        self.denied("E_MISSING_FIXED")

    def test_geometry_must_equal_12g(self):
        body = self.body()
        banks = list(mu.policy()["banks"])
        banks[1] = (banks[1][0], banks[1][1]+mu.G)
        body["/memory@0"]["reg"] = b"".join(mu.u64(a, b-a) for a, b in banks)
        self.replace_dtb(body)
        self.denied("E_INSTALLED_CONSERVATION")

    def test_reject_high_efi_grant_unknown_efi_and_unproven_copy(self):
        original = self.blobs["efi.bin"]
        bank2 = mu.policy()["banks"][2][0]
        for raw, reason in (
                (original+mu.descriptor(7, bank2, 1), "E_EFI_DISAGREEMENT"),
                (original+mu.descriptor(99, bank2, 1), "E_UNKNOWN_EFI"),
                (original.replace(mu.descriptor(4, mu.policy()["heap"], 16),
                                  mu.descriptor(7, mu.policy()["heap"], 16)), "E_LIVE_COPY")):
            self.commit("efi.bin", raw)
            doc = self.snapshot()
            doc["efi"]["sha256"] = records.digest(raw)
            self.replace_snapshot(doc)
            trace = self.trace()
            trace["final_efi"]["efi_sha256"] = records.digest(raw)
            self.commit("trace.json", serialize(trace))
            self.denied(reason)

    def test_fixed_file_cli_has_no_capture_write_or_identifiers(self):
        work = mu.ROOT/"build/handoff-record"
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as local:
            path = Path(local)
            files = {"record.json": self.raw, **self.blobs}
            for key, blob in files.items():
                (path/key).write_bytes(blob)
            raw, inputs = layer.files(path, self.expected, True)
            self.assertEqual(h.evaluate(raw, inputs, self.expected, kind="synthetic",
                                       handoff_only=True)["status"], "synthetic-only")
            with redirect_stdout(StringIO()) as log:
                code = h.main(["--capture", str(path), "--manifest-sha256", self.expected,
                               "--handoff-only"])
            self.assertEqual(code, 2)
            self.assertNotIn(str(path), log.getvalue())
            self.assertNotIn(self.man["identity"]["boot_id"], log.getvalue())
            self.assertEqual({p.name: p.read_bytes() for p in path.iterdir()}, files)
            self.assertEqual(h.capture(path, None, True)["reasons"], ["E_SHA256"])
            self.assertEqual(h.capture(path, self.expected)["reasons"], ["E_MISSING_XNU_JSON"])


if __name__ == "__main__":
    unittest.main()
